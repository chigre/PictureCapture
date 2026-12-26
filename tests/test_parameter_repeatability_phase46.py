"""Phase 46: synthetic child-runner witnesses, not native repeatability results."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_parameter_sensitivity_study_phase40 import fixture, fake_runner
import run_parameter_repeatability_study as repeatability


def test_baseline_only_repeats_use_development_and_all_pairs(tmp_path):
    plan = fixture(tmp_path)
    calls = []
    def runner(*args):
        pred = fake_runner(*args)
        calls.append((pred["split"], pred["config"]))
        pred["timing_ms"] = float(len(calls))
        return pred
    report = repeatability.run(plan,tmp_path/"repeat",repeats=3,runner=runner)
    assert report["complete"] and report["attempted"] == 3
    assert calls == [("development","baseline")]*3
    group = report["groups"][0]
    assert len(group["pairwise_comparisons"]) == 3
    assert group["coordinate_stable"] and group["coordinate_word_stable"]
    assert group["timing"]["median_ms"] == 2.
    assert group["timing"]["range_ms"] == 2.
    assert (tmp_path/"repeat/000002-attempt.json").exists()


def test_word_drift_and_evidence_count_drift_distinct_from_coordinate_drift(tmp_path):
    plan = fixture(tmp_path)
    calls = []
    def runner(*args):
        pred = fake_runner(*args)
        calls.append(1)
        if len(calls) == 2:
            pred["markers"][0]["word"] = "b"
            pred["runtime_evidence"]["fields"]["columns"] = [
                {"site":"fixture","evidence":"call_input","value":1,"count":2}]
        return pred
    report = repeatability.run(plan,tmp_path/"repeat",repeats=2,runner=runner)
    group = report["groups"][0]
    assert group["coordinate_stable"] and group["count_stable"]
    assert not group["coordinate_word_stable"] and not group["runtime_evidence_stable"]
    assert group["pairwise_comparisons"][0]["changed_runtime_fields"] == ["columns"]


def test_changed_full_input_hash_blocks_summary(tmp_path):
    plan=fixture(tmp_path)
    calls=[]
    def runner(*args):
        pred=fake_runner(*args)
        calls.append(1)
        if len(calls)==2:
            pred["detector_input_sha256"]="d"*64
        return pred
    report=repeatability.run(plan,tmp_path/"repeat",repeats=2,runner=runner)
    assert not report["complete"] and report["failed"] == 0 and report["groups"] is None
    assert "inputs differ" in report["evaluation_error"]


def test_failed_attempt_is_not_empty_prediction_or_dropped(tmp_path):
    plan=fixture(tmp_path)
    calls=[]
    def runner(*args):
        calls.append(1)
        if len(calls)==2:
            raise TimeoutError("fixture")
        return fake_runner(*args)
    report=repeatability.run(plan,tmp_path/"repeat",repeats=3,runner=runner)
    assert not report["complete"] and report["attempted"]==3 and report["failed"]==1
    assert report["summary"] is None and report["groups"] is None


def test_explicit_variants_interleaved_per_round_and_not_pooled(tmp_path):
    plan=fixture(tmp_path)
    report=repeatability.run(plan,tmp_path/"repeat",repeats=3,
                             selected=["baseline","score3"],runner=fake_runner)
    assert report["complete"] and len(report["groups"])==2
    for r in range(1,4):
        assert {a["key"][2] for a in report["attempts"] if a["repeat"]==r}=={"baseline","score3"}
    assert report["summary"]["page_configuration_groups"]==2
    assert all(g["repeats"]==3 for g in report["groups"])


@pytest.mark.parametrize("n,names",[(1,None),(11,None),(True,None),
                                    (2,["score3"]),(2,["baseline","unknown"]),
                                    (2,["baseline","baseline"])])
def test_invalid_repeat_plan_fails_before_creating_output(tmp_path,n,names):
    plan=fixture(tmp_path)
    target=tmp_path/"repeat"
    with pytest.raises(ValueError):
        repeatability.run(plan,target,repeats=n,selected=names,runner=fake_runner)
    assert not target.exists()


@pytest.mark.parametrize("fault", ["missing", "null", "bool", "negative", "float"])
def test_phase49_invalid_outcomes_block_repeatability(tmp_path, fault):
    plan = fixture(tmp_path)
    calls = []
    def runner(*args):
        pred = fake_runner(*args)
        calls.append(1)
        if len(calls) == 2:
            evidence = pred["runtime_evidence"]
            if fault == "missing":
                del evidence["outcomes"]
            else:
                evidence["outcomes"] = {
                    "null": None, "bool": {"gate": False},
                    "negative": {"gate": -1}, "float": {"gate": 0.0},
                }[fault]
        return pred
    report = repeatability.run(plan, tmp_path/"repeat", repeats=2, runner=runner)
    assert not report["complete"] and report["failed"] == 1
    assert report["groups"] is None and report["summary"] is None
    assert "runtime outcome evidence" in report["attempts"][1]["error"]


def test_phase49_outcome_count_drift_detected_without_marker_drift(tmp_path):
    plan = fixture(tmp_path)
    calls = []
    def runner(*args):
        pred = fake_runner(*args)
        pred["runtime_evidence"]["outcomes"] = {"gate": len(calls)}
        calls.append(1)
        return pred
    report = repeatability.run(plan, tmp_path/"repeat", repeats=2, runner=runner)
    assert report["complete"]
    group = report["groups"][0]
    assert group["coordinate_word_stable"] and group["count_stable"]
    assert not group["runtime_evidence_stable"]
    assert not group["pairwise_comparisons"][0]["same_runtime_outcomes"]
    assert group["pairwise_comparisons"][0]["changed_runtime_fields"] == []
