"""Phase 36 offline ablation tests; all labels here are synthetic."""
from dataclasses import asdict, fields
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest
from picture_capture.ocr.candidate_scoring import CandidateScoreFeatures
from picture_capture.ocr.engine_quality_scoring import EngineQualityFeatures

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "evaluate_ocr_score_ablation.py"
SPEC = importlib.util.spec_from_file_location("evaluate_ocr_score_ablation", SCRIPT)
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


def candidate_features(**enabled):
    return asdict(CandidateScoreFeatures(**{
        f.name: enabled.get(f.name, False) for f in fields(CandidateScoreFeatures)}))


def q_features(**overrides):
    value = dict(score=4., confidence=.9, accepted=True, structural_cue=False,
                 strong_visual_fallback=False, peer_typography_match=False,
                 boundary_present=False, boundary_strength=0., forced_accept=False,
                 forced_reject=False, repair_count=0)
    value.update(overrides)
    return asdict(EngineQualityFeatures(**value))


def fixture():
    rows = []
    for split, project in (("development", "book-a"), ("validation", "book-b")):
        common = dict(split=split, project=project, page="001", stratum="latin",
                      label_source="synthetic_fixture")
        rows.extend([
            dict(common, id=project+"-positive", kind="candidate", is_headword=True,
                 features=candidate_features(parsed=True, left_evidence=True, selected_pos=True)),
            dict(common, id=project+"-negative", kind="candidate", is_headword=False,
                 features=candidate_features(parsed=True, left_evidence=True)),
            dict(common, id=project+"-pair", kind="quality_pair",
                 left_correct=True, right_correct=False,
                 left=q_features(score=4.5), right=q_features(structural_cue=True)),
            dict(common, id=project+"-tie", kind="quality_pair",
                 left_correct=False, right_correct=True, left=q_features(), right=q_features()),
            dict(common, id=project+"-both", kind="quality_pair",
                 left_correct=True, right_correct=True, left=q_features(), right=q_features()),
            dict(common, id=project+"-neither", kind="quality_pair",
                 left_correct=False, right_correct=False, left=q_features(), right=q_features()),
        ])
    return dict(format="picture-capture-score-study-v1", dataset_kind="synthetic", rows=rows)


def test_score_ablation_changes_candidate_gate_and_quality_ranking_without_mutation():
    payload = fixture()
    before = deepcopy(payload)
    result = study.evaluate(payload, [5.5])
    assert payload == before
    assert len(result["cohorts"]) == 4
    cohort = next(r for r in result["cohorts"] if r["split"] == "validation" and r["stratum"] is None)
    c = {r["variant"]: r for r in cohort["candidate_score_only"]}
    q = {r["variant"]: r for r in cohort["quality_ranking_only"]}
    assert (c["baseline"]["tp"], c["baseline"]["tn"]) == (1, 1)
    assert c["without_selected_pos"]["fn"] == 1
    assert c["without_selected_pos"]["changed_vs_baseline"] == 1
    assert q["baseline"]["incorrect_rankings"] == 1
    assert q["baseline"]["ties_on_decisive_pairs"] == 1
    assert q["baseline"]["both_correct"] == q["baseline"]["neither_correct"] == 1
    assert q["without_structure_bonus"]["correct_rankings"] == 1
    assert q["without_structure_bonus"]["correct_fraction_including_ties"] == .5
    assert q["without_structure_bonus"]["ranking_coverage"] == .5


@pytest.mark.parametrize("change", ["leakage", "duplicate", "unverified_label",
                                  "missing_feature", "numeric_bool", "nan", "missing_split"])
def test_invalid_study_fails_closed(change):
    payload = fixture()
    if change == "leakage":
        payload["rows"][-1]["project"] = "book-a"
    elif change == "duplicate":
        payload["rows"].append(deepcopy(payload["rows"][0]))
    elif change == "unverified_label":
        payload["rows"][0]["label_source"] = "ocr_accepted"
    elif change == "missing_feature":
        payload["rows"][0]["features"].pop("parsed")
    elif change == "numeric_bool":
        payload["rows"][0]["features"]["parsed"] = 1
    elif change == "nan":
        payload["rows"][2]["left"]["confidence"] = float("nan")
    elif change == "missing_split":
        payload["rows"] = payload["rows"][:6]
    with pytest.raises(ValueError):
        study.evaluate(payload)


def test_ablation_cli_and_undefined_metrics(tmp_path):
    payload = fixture()
    path = tmp_path / "study.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    original = path.read_bytes()
    result = subprocess.run([sys.executable, str(SCRIPT), str(path), "--threshold", "12"],
                            capture_output=True, text=True, check=True, timeout=30)
    output = json.loads(result.stdout)
    assert output["dataset_kind"] == "synthetic"
    assert output["thresholds"] == [12.]
    assert output["cohorts"][0]["candidate_score_only"][0]["precision"] is None
    assert path.read_bytes() == original
