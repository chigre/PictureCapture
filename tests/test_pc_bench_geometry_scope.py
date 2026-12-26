"""Geometry-only evidence cannot be misreported as text recognition."""
import json

import pytest

from picture_capture.quality.pc_bench import compare_runs, evaluate, produce_predictions
from test_pc_bench_pilot import fixture, save, entry


def geometry_run(mp, entries):
    return produce_predictions(mp, split="test", revision="a" * 40,
        config_sha256="b" * 64, model_sha256="c" * 64,
        detect=lambda *_: entries, prediction_scope="geometry_only")


def test_geometry_metrics_are_scored_but_text_metrics_are_null(tmp_path):
    mp, rp, _, _ = fixture(tmp_path)
    run = geometry_run(mp, [entry(10, ""), entry(30, "")])
    assert run["prediction_scope"] == "geometry_only"
    save(rp, run)
    report = evaluate(mp, rp, page_details=True)
    assert report["prediction_scope"] == "geometry_only" and report["text_unit"] is None
    for row in [report["pooled"], report["per_page"][0], report["per_dictionary"]["book1"],
                report["per_language"]["mixed"], report["per_layout"]["horizontal"]]:
        assert row["f1"] == 1 and row["reference_chars"] == 5
        for metric in ("exact_text", "matched_edits", "matched_reference_chars",
                       "end_to_end_edits", "matched_exact_rate", "all_reference_exact_rate",
                       "all_prediction_exact_rate", "matched_cer", "end_to_end_cer"):
            assert row[metric] is None


def test_geometry_comparison_preserves_null_text_and_missing_markers(tmp_path):
    mp, rp, _, _ = fixture(tmp_path)
    save(rp, geometry_run(mp, [entry(10, ""), entry(30, "")]))
    cp = tmp_path / "candidate.json"
    save(cp, geometry_run(mp, [entry(10, "")]))
    report = compare_runs(mp, rp, cp)
    assert report["delta"]["pooled"]["fn"] == 1
    assert report["delta"]["pooled"]["matched_cer"] is None
    assert report["per_page"][0]["regression_signals"] == ["fn"]


def test_cannot_compare_geometry_with_text_run(tmp_path):
    mp, rp, _, _ = fixture(tmp_path)
    cp = tmp_path / "candidate.json"
    save(cp, geometry_run(mp, [entry(10, "")]))
    with pytest.raises(ValueError):
        compare_runs(mp, rp, cp)


def test_scope_rejects_text_and_unknown_scope(tmp_path):
    mp, rp, _, _ = fixture(tmp_path)
    with pytest.raises(ValueError):
        geometry_run(mp, [entry(10, "not geometry")])
    run = geometry_run(mp, [entry(10, "")])
    run["pages"][0]["entries"][0]["text"] = "unexpected"
    save(rp, run)
    with pytest.raises(ValueError):
        evaluate(mp, rp)
    run["prediction_scope"] = "unknown"
    save(rp, run)
    with pytest.raises(ValueError):
        evaluate(mp, rp)
