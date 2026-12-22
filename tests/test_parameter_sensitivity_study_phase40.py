"""Phase 40 study orchestration; fake detector outcomes, never native scan accuracy."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_parameter_sensitivity_study as study
import evaluate_page_detection_study as page_study


def save(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def spec(path):
    return {"path": path.name, "sha256": study.digest(path.read_bytes())}


def fixture(tmp_path):
    pages = []
    for i, split in enumerate(("development", "validation")):
        image = tmp_path / (split+".png")
        with Image.new("RGB", (20,20), (i*100,0,0)) as im:
            im.save(image)
        settings = save(tmp_path/(split+"-settings.json"), {})
        ref = save(tmp_path/(split+"-ref.json"), {
            "format":"picture-capture-page-reference-v1", "project":"book-"+split,
            "page":"001", "split":split, "stratum":"latin", "image_sha256":spec(image)["sha256"],
            "source_size":[20,20], "reviewer":"human", "label_source":"independent_manual_review",
            "complete_page_reviewed":True, "transform":"identity",
            "lanes":[{"id":"a","source_box":[0,0,20,20]}],
            "markers":[{"id":"r","source_xy":[1,1],"lane":"a","word":"a"}]})
        pages.append({"image":spec(image),"settings":spec(settings),"reference":spec(ref),"page_index":i})
    plan = {"format":"picture-capture-sensitivity-plan-v1","mode":"paddleocr","revision":"test",
            "tolerance_u":2,"tolerance_v":2,"timeout_seconds":30,"pages":pages,
            "configurations":[{"name":"baseline","overrides":{}},
                              {"name":"score3","overrides":{"paddle_min_candidate_score":3}},
                              {"name":"score7","overrides":{"paddle_min_candidate_score":7}}]}
    return save(tmp_path/"plan.json",plan)


def fake_runner(plan, page, ref, config, base):
    from picture_capture.models import AppSettings
    settings = AppSettings()
    initial = {key: getattr(settings, key) for key in study.STUDY_RANGES}
    return {**{k:ref[k] for k in ("project","page","split","stratum","image_sha256","source_size")},
            "format":"picture-capture-page-prediction-v1","config":config["name"],"mode":plan["mode"],
            "revision":plan["revision"],"page_index":page["page_index"],"timing_ms":1.,
            "settings_sha256":page["settings"]["sha256"],"rules_sha256":None,"profile_sha256":None,
            "detector_input_sha256":"c"*64,"study_overrides":config["overrides"],
            "baseline_study_values":initial,"detector_input_study_values":{**initial,**config["overrides"]},
            "runtime_evidence":{"format":"picture-capture-runtime-evidence-v1",
                                "fields":{key:[] for key in study.STUDY_RANGES}, "outcomes":{}},
            "markers":[{"id":"p","source_xy":[1,1],"word":"a"}]}


def test_development_freeze_validation_only_two_configs(tmp_path):
    plan = fixture(tmp_path)
    report = study.run(plan,"development",tmp_path/"dev",runner=fake_runner)
    assert report["complete"] and report["attempted"] == 3
    selection = study.freeze(plan,tmp_path/"dev/report.json","score3","human")
    lock = save(tmp_path/"freeze.json",selection)
    result = study.run(plan,"validation",tmp_path/"val",freeze_path=lock,
                       report_path=tmp_path/"dev/report.json",runner=fake_runner)
    assert result["complete"] and result["attempted"] == 2
    assert {a["key"][2] for a in result["attempts"]} == {"baseline","score3"}
    assert all(a["key"][0]=="book-validation" for a in result["attempts"])
    assert (tmp_path/"val/000001-attempt.json").exists()


def test_failed_attempt_blocks_evaluation_and_freeze(tmp_path):
    plan = fixture(tmp_path)
    def fail(plan,page,ref,config,base):
        if config["name"]=="score3":
            raise TimeoutError("fixture timeout")
        return fake_runner(plan,page,ref,config,base)
    result = study.run(plan,"development",tmp_path/"dev",runner=fail)
    assert not result["complete"] and result["failed"] == 1 and result["evaluation"] is None
    assert result["attempted"] == 3 and result["attempts"][1]["status"] == "failed"
    with pytest.raises(ValueError,match="complete development"):
        study.freeze(plan,tmp_path/"dev/report.json","score7","human")


@pytest.mark.parametrize("fault",["changed_input","invalid_field","duplicate_vector","two_factors","bad_range"])
def test_manifest_rejects_unsafe_or_changed_plan(tmp_path,fault):
    path = fixture(tmp_path)
    value = json.loads(path.read_bytes())
    if fault=="changed_input":
        (tmp_path/value["pages"][0]["settings"]["path"]).write_text("{} ",encoding="utf-8")
    elif fault=="invalid_field":
        value["configurations"][1]["overrides"]={"paddle_enable_lens":1}
    elif fault=="duplicate_vector":
        value["configurations"][2]["overrides"]=value["configurations"][1]["overrides"]
    elif fault=="two_factors":
        value["configurations"][1]["overrides"]["paddle_rec_score_threshold"]=.4
    else:
        value["configurations"][1]["overrides"]={"paddle_min_candidate_score":100}
    save(path,value)
    with pytest.raises(ValueError):
        study.manifest(path)


def test_validation_without_freeze_or_tampered_report_rejected(tmp_path):
    plan = fixture(tmp_path)
    with pytest.raises(ValueError,match="requires freeze"):
        study.run(plan,"validation",tmp_path/"val",runner=fake_runner)
    study.run(plan,"development",tmp_path/"dev",runner=fake_runner)
    report = tmp_path/"dev/report.json"
    lock = save(tmp_path/"freeze.json",study.freeze(plan,report,"score3","human"))
    report.write_bytes(report.read_bytes()+b" ")
    with pytest.raises(ValueError,match="freeze does not match"):
        study.run(plan,"validation",tmp_path/"val",freeze_path=lock,report_path=report,runner=fake_runner)


def test_migrated_setting_override_reaches_detector_without_second_load(tmp_path):
    from picture_capture.models import AppSettings
    path = save(tmp_path/"legacy.json",{"paddle_rec_score_threshold":.45})
    settings = AppSettings.from_json(path)
    original = path.read_bytes()
    page_study.apply_study_overrides(settings,{"paddle_rec_score_threshold":.45,
                                               "paddle_min_candidate_score":4})
    assert settings.paddle_rec_score_threshold == .45
    assert settings.paddle_min_candidate_score == 4
    assert path.read_bytes() == original


def test_incorrect_parameter_echo_is_failure_not_accuracy(tmp_path):
    plan = fixture(tmp_path)
    def wrong(*args):
        result = fake_runner(*args)
        if result["config"]=="score3":
            result["detector_input_study_values"]["paddle_min_candidate_score"]=1
        return result
    report = study.run(plan,"development",tmp_path/"dev",runner=wrong)
    assert not report["complete"] and report["evaluation"] is None
    assert "did not reach" in report["attempts"][1]["error"]

def test_batch_reports_unobserved_site_separately_from_identical_final_markers(tmp_path):
    plan = fixture(tmp_path)
    report = study.run(plan,"development",tmp_path/"dev",runner=fake_runner)
    assert report["complete"]
    assert len(report["runtime_comparisons"]) == 2
    assert all(row["status"] == "not_observed" and row["same_coordinate_multiset"]
               for row in report["runtime_comparisons"])


def test_missing_runtime_evidence_blocks_complete_report(tmp_path):
    plan = fixture(tmp_path)
    def missing(*args):
        result = fake_runner(*args)
        result.pop("runtime_evidence")
        return result
    result = study.run(plan,"development",tmp_path/"dev",runner=missing)
    assert not result["complete"] and result["failed"] == 3

@pytest.mark.parametrize("field,value", [
    ("ordinary_auto_layout", 1), ("analysis_denoise_strength", "invalid"),
    ("profile_cjk_right_context_width_percent", 80.5), ("column_track_radius", True)])
def test_extended_study_types_are_strict(field, value):
    with pytest.raises(ValueError):
        page_study.validate_overrides({field: value})


def test_extended_study_typed_overrides():
    from picture_capture.models import AppSettings
    settings = page_study.apply_study_overrides(AppSettings(), {
        "ordinary_auto_layout": False, "analysis_denoise_strength": "weak",
        "profile_cjk_right_context_width_percent": 100, "column_track_radius": 6})
    assert settings.ordinary_auto_layout is False
    assert settings.analysis_denoise_strength == "weak"
    assert type(settings.profile_cjk_right_context_width_percent) is int
    assert type(settings.column_track_radius) is float
    assert len(study.STUDY_RANGES) == 74

def test_complete_run_matrix_keeps_all_fields_and_unvaried_distinct(tmp_path):
    plan = fixture(tmp_path)
    report = study.run(plan,"development",tmp_path/"dev",runner=fake_runner)
    assert report["complete"]
    matrix = report["parameter_evidence_matrix"]
    fields = {r["field"]:r for r in matrix["fields"]}
    assert set(fields) == set(study.STUDY_RANGES)
    score = fields["paddle_min_candidate_score"]
    assert score["comparisons"] == 2 and score["study_status"] == "compared"
    assert all(v["status_counts"] == {"not_observed":1} for v in score["variants"])
    assert fields["analysis_denoise_strength"]["study_status"] == "not_varied"
    assert fields["analysis_denoise_strength"]["comparisons"] == 0


def test_matrix_failure_cannot_publish_complete_evaluation(tmp_path,monkeypatch):
    import study_evidence_matrix
    plan = fixture(tmp_path)
    def fail(*args):
        raise ValueError("matrix fixture")
    monkeypatch.setattr(study_evidence_matrix,"build_matrix",fail)
    report = study.run(plan,"development",tmp_path/"dev",runner=fake_runner)
    assert not report["complete"] and report["evaluation"] is None
    assert "parameter_evidence_matrix" not in report

def test_complete_run_adds_project_effects_and_identical_input_witnesses(tmp_path):
    plan = fixture(tmp_path)
    report = study.run(plan,"development",tmp_path/"dev",runner=fake_runner)
    assert report["complete"]
    groups = report["paired_project_effects"]["groups"]
    assert len(groups) == 4
    assert all(g["paired_deltas"]["f1"]["status"] == "insufficient_projects" for g in groups)
    assert len(report["identical_input_comparisons"]) == 2
    assert all(r["same_coordinate_and_word_multiset"] for r in report["identical_input_comparisons"])


def test_bool_numeric_detector_echo_is_not_equivalent(tmp_path):
    plan = fixture(tmp_path)
    value = json.loads(plan.read_bytes())
    value["configurations"][1]["overrides"] = {"ordinary_auto_layout": True}
    save(plan,value)
    def wrong(*args):
        result = fake_runner(*args)
        if result["config"] == "score3":
            result["detector_input_study_values"]["ordinary_auto_layout"] = 1
        return result
    report = study.run(plan,"development",tmp_path/"dev",runner=wrong)
    assert not report["complete"]
    assert "did not reach" in report["attempts"][1]["error"]

@pytest.mark.parametrize("field,value", [
    ("columns",13), ("manual_x",2.5), ("darkness_threshold",766),
    ("analysis_threshold_mode","bad"), ("separator_y_ink_safe_ink_threshold",185.5),
    ("separator_y_ink_safe_gap_ink_ratio",.11), ("crop_to_bottom_y",1),
])
def test_phase45_new_field_guardrails(field,value):
    with pytest.raises(ValueError):
        page_study.validate_overrides({field:value})

def test_phase47_shared_separator_study_allowed_in_ordinary_mode(tmp_path):
    plan=fixture(tmp_path)
    value=json.loads(plan.read_bytes())
    value["mode"]="left_edge"
    value["configurations"]=[{"name":"baseline","overrides":{}},
                              {"name":"refine","overrides":{"paddle_separator_search_ratio":.4}},
                              {"name":"white","overrides":{"white_threshold_low":650}}]
    save(plan,value)
    assert study.manifest(plan)[1]["mode"]=="left_edge"
    value["configurations"][1]["overrides"]={"paddle_band_width_ratio":80}
    save(plan,value)
    with pytest.raises(ValueError,match="OCR parameter sweep"):
        study.manifest(plan)


@pytest.mark.parametrize("field,value", [
    ("white_threshold_high",1001), ("paddle_band_left_margin",1.5),
    ("paddle_band_width_ratio",0), ("paddle_separator_search_ratio",.81),
    ("paddle_header_rule_ink_ratio",.99), ("paddle_auto_header_rule",1),
])
def test_phase47_bounds(field,value):
    with pytest.raises(ValueError):
        page_study.validate_overrides({field:value})


@pytest.mark.parametrize("fault", ["missing", "null", "list", "blank_key", "bool", "negative", "float"])
def test_phase49_invalid_outcomes_block_sensitivity_report(tmp_path, fault):
    plan = fixture(tmp_path)
    def runner(*args):
        pred = fake_runner(*args)
        if pred["config"] == "score3":
            evidence = pred["runtime_evidence"]
            if fault == "missing":
                del evidence["outcomes"]
            else:
                evidence["outcomes"] = {
                    "null": None, "list": [], "blank_key": {" ": 1},
                    "bool": {"gate": True}, "negative": {"gate": -1},
                    "float": {"gate": 1.0},
                }[fault]
        return pred
    report = study.run(plan, "development", tmp_path/"dev", runner=runner)
    assert not report["complete"] and report["failed"] == 1
    assert report["evaluation"] is None
    assert "runtime outcome evidence" in report["attempts"][1]["error"]


def test_phase49_zero_outcome_is_valid(tmp_path):
    plan = fixture(tmp_path)
    def runner(*args):
        pred = fake_runner(*args)
        pred["runtime_evidence"]["outcomes"] = {"gate": 0}
        return pred
    report = study.run(plan, "development", tmp_path/"dev", runner=runner)
    assert report["complete"] and report["failed"] == 0
