"""Offline capture and manual join contracts; synthetic observations, no native engines."""
from dataclasses import asdict, fields
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from picture_capture.ocr import candidate_scoring, engine_quality_scoring

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("collect_ocr_score_study", ROOT / "scripts/collect_ocr_score_study.py")
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


def features():
    return candidate_scoring.CandidateScoreFeatures(**{
        f.name: f.name in {"parsed", "left_evidence"} for f in fields(candidate_scoring.CandidateScoreFeatures)})


def quality():
    return engine_quality_scoring.EngineQualityFeatures(
        accepted=True, score=4., confidence=.9, structural_cue=False,
        strong_visual_fallback=False, peer_typography_match=False,
        boundary_present=False, boundary_strength=0., forced_accept=False,
        forced_reject=False, repair_count=0)


def test_capture_keeps_exact_objects_and_ignores_special_score_row():
    observer = study.Capture()
    owner = SimpleNamespace(score_candidate=candidate_scoring.score_candidate)
    q_owner = SimpleNamespace(score_engine_quality=engine_quality_scoring.score_engine_quality)
    row = {"source_x": 0, "source_y": 0, "text": "alpha", "normalized_headword": "alpha"}
    special = {"parser_stage": "chinese_visual_projection_rescue", "score": 8.}
    def filter_fn():
        row["score"] = owner.score_candidate(features())
        return [], [{"meta": {}}, row, special]
    original = owner.score_candidate
    observer.filter_call(filter_fn, owner)
    assert owner.score_candidate is original
    pair = {"paddle_y": 0, "tesseract_y": 1,
            "paddle_source_x": 0, "paddle_source_y": 0,
            "tesseract_source_x": 0, "tesseract_source_y": 1}
    for prefix in ("paddle", "tesseract"):
        observer.quality_call(lambda p, n: q_owner.score_engine_quality(quality()), q_owner, pair, prefix)
    report = {"columns": [{"column": 0, "candidates": [row, special],
                           "ocr_y_comparison": [pair]}]}
    observer.report_call(lambda p: {}, report)
    result = observer.rows((10, 10))
    assert len(result) == 2 and observer.special_rows == 1
    assert result[0]["source_xy"] == [0, 0] and result[0]["features"] == asdict(features())
    assert result[1]["left"]["features"] == asdict(quality())
    report["columns"][0]["candidates"][0] = dict(row)
    with pytest.raises(ValueError, match="exact observed"):
        observer.rows((10, 10))


def test_capture_mismatch_cannot_be_silently_swallowed():
    observer = study.Capture()
    owner = SimpleNamespace(score_candidate=candidate_scoring.score_candidate)
    original = owner.score_candidate
    def filter_fn():
        owner.score_candidate(features())
        return [], []
    with pytest.raises(ValueError, match="count mismatch"):
        observer.filter_call(filter_fn, owner)
    assert owner.score_candidate is original
    with pytest.raises(ValueError, match="capture failed"):
        observer.rows((10, 10))


def capture_files(tmp_path, project, split):
    path = tmp_path / (project + ".json")
    value = dict(format="picture-capture-score-capture-v1", project=project, page="001",
                 stratum="latin", split=split, provenance={"image_sha256": study.digest(project.encode())},
                 rows=[dict(id=project+"-c", kind="candidate", features=asdict(features())),
                       dict(id=project+"-q", kind="quality_pair",
                            left={"features": asdict(quality())}, right={"features": asdict(quality())})])
    path.write_text(json.dumps(value), encoding="utf-8")
    label_path = tmp_path / (project + "-labels.json")
    labels = study.label_template(path)
    assert labels["labels"][0]["is_headword"] is None
    labels["reviewer"] = "reviewer-1"
    labels["labels"][0].update(include=True, is_headword=True)
    labels["labels"][1].update(include=True, same_physical_headword=True, left_correct=True, right_correct=False)
    label_path.write_text(json.dumps(labels), encoding="utf-8")
    return path, label_path


def test_join_integrates_with_phase36_evaluator(tmp_path):
    a = capture_files(tmp_path, "a", "development")
    b = capture_files(tmp_path, "b", "validation")
    before = [p.read_bytes() for pair in (a, b) for p in pair]
    result = study.join_labels([a, b])
    assert len(result["rows"]) == 4
    assert len(study.evaluator.evaluate(result)["cohorts"]) == 4
    assert [p.read_bytes() for pair in (a, b) for p in pair] == before


@pytest.mark.parametrize("fault", ["changed_capture", "unreviewed", "missing", "pair_identity",
                                  "excluded_without_reason", "duplicate_label", "duplicate_page"])
def test_label_join_rejects_unresolved_or_ambiguous_data(tmp_path, fault):
    a = capture_files(tmp_path, "a", "development")
    b = capture_files(tmp_path, "b", "validation")
    labels = json.loads(a[1].read_text(encoding="utf-8"))
    if fault == "changed_capture":
        a[0].write_bytes(a[0].read_bytes() + b" ")
    elif fault == "unreviewed":
        labels["labels"][0]["include"] = None
    elif fault == "missing":
        labels["labels"].pop()
    elif fault == "pair_identity":
        labels["labels"][1]["same_physical_headword"] = False
    elif fault == "excluded_without_reason":
        labels["labels"][0]["include"] = False
    elif fault == "duplicate_label":
        labels["labels"].append(labels["labels"][0])
    a[1].write_text(json.dumps(labels), encoding="utf-8")
    with pytest.raises(ValueError):
        study.join_labels([a, a, b] if fault == "duplicate_page" else [a, b])

def test_projection_mutation_consumes_snapshot_without_shifting_later_rows():
    observer = study.Capture()
    owner = SimpleNamespace(score_candidate=candidate_scoring.score_candidate)
    changed = {"source_x": 0, "source_y": 0}
    normal = {"source_x": 0, "source_y": 4}
    appended = {"parser_stage": "chinese_visual_projection_rescue"}
    special = "chinese_visual_projection_rescue"
    expected = candidate_scoring.CandidateScoreFeatures(**{
        f.name: f.name == "selected_pos" for f in fields(candidate_scoring.CandidateScoreFeatures)})

    def filter_fn():
        owner.score_candidate(features())
        normal["score"] = owner.score_candidate(expected)
        changed.update(parser_stage=special, score=8.75)
        return [], [{"meta": {"line_count": 2}}, changed, normal, appended]

    observer.filter_call(filter_fn, owner)
    observer.report_call(lambda p: {}, {"columns": [
        {"column": 0, "candidates": [changed, normal, appended],
         "tesseract": {"skipped": True}}]})
    rows = observer.rows((10, 10))
    assert len(rows) == 1 and rows[0]["features"] == asdict(expected)
    assert rows[0]["source_xy"] == [0, 4]
    assert observer.special_rows == 2
    assert observer.summary["tesseract_skipped_columns"] == 1
    assert observer.rows((10, 10)) == rows and observer.special_rows == 2


def test_real_filter_snapshot_association_without_native_ocr():
    from PIL import Image
    from picture_capture import paddle_headwords_core as core
    from picture_capture.models import AppSettings
    from picture_capture.ocr import candidate_filter
    from picture_capture.ocr.headword_models import OCRRecord

    observer = study.Capture()
    with Image.new("RGB", (160, 120), "white") as image:
        _, rows = observer.filter_call(
            core.filter_headword_records, candidate_filter,
            [OCRRecord("árbol m. tree", .99, (2, 20, 135, 35))],
            image, 45, 12, AppSettings(ocr_language="spa"))
    observed = [row for row in rows if "meta" not in row]
    assert len(observed) == 1
    # Source-coordinate attachment is normally done by the page owner.
    geometry = SimpleNamespace(x_at=lambda c, y: 12,
                               canonical_to_source=lambda x, y: (x, y))
    core._attach_source_candidate_coordinates(rows, geometry, 0)
    observer.report_call(lambda p: {}, {"columns": [{"column": 0, "candidates": rows}]})
    result = observer.rows((160, 200))
    assert len(result) == 1
    assert result[0]["source_xy"][0] == 12
    assert result[0]["score"] == observed[0]["score"]


def test_review_packet_masks_scores_and_engine_and_joins_without_reconstruction(tmp_path):
    a = capture_files(tmp_path, "a", "development")
    b = capture_files(tmp_path, "b", "validation")
    for path, label_path in (a, b):
        capture = json.loads(path.read_bytes())
        capture["source_size"] = [100, 100]
        observation = dict(source_xy=[0, 2], ocr_text="alpha text", lemma="alpha",
                           engine="paddle", score=7.0, q=8.0, confidence=.99)
        capture["rows"][0].update(column=0, **observation)
        capture["rows"][1]["column"] = 0
        for side in ("left", "right"):
            capture["rows"][1][side].update(observation)
        path.write_text(json.dumps(capture), encoding="utf-8")
        packet = study.review_packet(path)
        assert packet["source"]["size"] == [100, 100]
        c, q = packet["labels"]
        assert set(c["observation"]) == {"kind", "column", "source_xy", "ocr_text", "lemma"}
        assert set(q["observation"]["left"]) == {"source_xy", "ocr_text", "lemma"}
        assert c["include"] is None and q["left_correct"] is None
        packet["reviewer"] = "reviewer"
        c.update(include=True, is_headword=True)
        q.update(include=False, reason="pair refers to different entries")
        label_path.write_text(json.dumps(packet), encoding="utf-8")
    result = study.join_labels([a, b])
    assert len(result["rows"]) == 2
    assert all(c["exclusions"][0]["reason"] == "pair refers to different entries"
               for c in result["captures"])
    assert result["rows"][0]["features"] == asdict(features())


@pytest.mark.parametrize("raw", [b'{"x":1,"x":2}', b'{"row":{"label":true,"label":false}}',
                                 b'{"score":NaN}', b'{"score":Infinity}'])
def test_strict_study_json_rejects_ambiguous_keys_and_nonfinite(raw):
    with pytest.raises(ValueError):
        study.strict_json(raw)


def test_excluded_capture_cannot_hide_project_split_leakage(tmp_path):
    a = capture_files(tmp_path, "a", "development")
    b = capture_files(tmp_path, "b", "validation")
    c = capture_files(tmp_path, "c", "validation")
    capture = json.loads(c[0].read_bytes())
    capture.update(project="a", page="002")
    c[0].write_text(json.dumps(capture), encoding="utf-8")
    labels = study.label_template(c[0])
    labels["reviewer"] = "reviewer"
    for label in labels["labels"]:
        label.update(include=False, reason="excluded for test")
    c[1].write_text(json.dumps(labels), encoding="utf-8")
    with pytest.raises(ValueError, match="project leakage"):
        study.join_labels([a, b, c])
