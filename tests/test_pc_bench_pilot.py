"""PC-Bench pilot contract only; no scanned dictionary accuracy claim."""
from hashlib import sha256
import json

import pytest

from picture_capture.quality.pc_bench import evaluate, page_counts


def entry(v, text, column=0):
    return dict(column=column, v=v, text=text)


def save(path, value):
    data = json.dumps(value, ensure_ascii=False).encode("utf-8")
    path.write_bytes(data)
    return sha256(data).hexdigest()


def fixture(tmp_path):
    source = tmp_path / "synthetic.bin"
    source.write_bytes(b"not a real scan")
    digest = sha256(source.read_bytes()).hexdigest()
    truth = tmp_path / "truth.json"
    truth_hash = save(truth, dict(schema="pc-bench-page-truth-v1",
        annotation_status="synthetic_contract", source_sha256=digest,
        coordinate_space="canonical_column_v", entries=[entry(10, "𠯩"), entry(30, "café")]))
    page = dict(id="page1", source_sha256=digest, truth_sha256=truth_hash,
                source_file=source.name, truth_file=truth.name)
    book = dict(id="book1", split="test", license="synthetic", provenance="fixture",
                language="mixed", layout="horizontal", pages=[page])
    manifest = dict(schema="pc-bench-manifest-v1", version="pilot1",
                    dataset_kind="synthetic_contract", dictionaries=[book])
    mp, rp = tmp_path / "manifest.json", tmp_path / "predictions.json"
    run = dict(schema="pc-bench-predictions-v1", manifest_sha256=save(mp, manifest),
               revision="a"*40, config_sha256="b"*64, model_sha256="c"*64,
               pages=[dict(dictionary_id="book1", page_id="page1", source_sha256=digest,
                           coordinate_space="canonical_column_v", status="ok",
                           entries=[entry(11, "𠯩"), entry(30, "cafe"), entry(90, "X")])])
    save(rp, run)
    return mp, rp, manifest, run


def test_geometry_first_and_unicode_counts():
    row = page_counts([entry(10, "wrong"), entry(30, "a"), entry(10, "a", 1)],
                      [entry(10, "a"), entry(30, "wrong")], 0)
    assert (row["tp"], row["fp"], row["fn"], row["exact_text"]) == (2, 1, 0, 0)
    assert page_counts([entry(0, "e\u0301")], [entry(0, "é")], 0)["matched_edits"] == 2


def test_complete_report_preserves_evidence_class(tmp_path):
    mp, rp, _, _ = fixture(tmp_path)
    report = evaluate(mp, rp, tolerance=2)
    p = report["pooled"]
    assert report["dataset_kind"] == "synthetic_contract"
    assert (p["tp"], p["fp"], p["fn"], p["exact_text"]) == (2, 1, 0, 1)
    assert p["matched_cer"] == .2 and p["end_to_end_cer"] == .4
    assert p["all_reference_exact_rate"] == .5
    assert report["per_dictionary"]["book1"] == p
    assert "𠯩" not in json.dumps(report, ensure_ascii=False)


def test_explicit_failure_is_scored_not_dropped(tmp_path):
    mp, rp, _, run = fixture(tmp_path)
    run["pages"][0].update(status="failed", entries=[])
    save(rp, run)
    p = evaluate(mp, rp)["pooled"]
    assert p["failed_pages"] == 1 and p["fn"] == 2 and p["end_to_end_cer"] == 1
    assert p["matched_cer"] is None and p["all_reference_exact_rate"] == 0


@pytest.mark.parametrize("fault", ["omitted", "duplicate", "other_split", "source", "truth",
                                    "wrong_label", "duplicate_book", "duplicate_source", "escape", "wrong_digest"])
def test_refuses_untrustworthy_inputs(tmp_path, fault):
    mp, rp, manifest, run = fixture(tmp_path)
    if fault == "omitted":
        run["pages"].clear()
    elif fault == "duplicate":
        run["pages"].append(dict(run["pages"][0]))
    elif fault == "other_split":
        run["pages"][0]["dictionary_id"] = "other"
    elif fault == "source":
        (tmp_path / "synthetic.bin").write_bytes(b"changed")
    elif fault == "truth":
        (tmp_path / "truth.json").write_bytes(b"changed")
    elif fault == "wrong_label":
        manifest["dataset_kind"] = "human_verified_scan"
    elif fault == "duplicate_book":
        manifest["dictionaries"].append(dict(manifest["dictionaries"][0], split="train"))
    elif fault == "duplicate_source":
        manifest["dictionaries"].append(dict(manifest["dictionaries"][0], id="book2", split="train"))
    elif fault == "escape":
        manifest["dictionaries"][0]["pages"][0]["source_file"] = "../synthetic.bin"
    run["manifest_sha256"] = save(mp, manifest)
    if fault == "wrong_digest":
        run["manifest_sha256"] = "0"*64
    save(rp, run)
    with pytest.raises(ValueError):
        evaluate(mp, rp)


def test_verified_empty_reference_is_not_missing_label():
    row = page_counts([entry(1, "a")], [], 0)
    assert row["fp"] == 1 and row["end_to_end_edits"] == 1 and row["reference_chars"] == 0
    with pytest.raises(ValueError):
        page_counts([], None, 0)



def test_micro_aggregation_and_strata_do_not_hide_failed_book(tmp_path):
    mp, rp, manifest, run = fixture(tmp_path)
    source = tmp_path / "second.bin"
    source.write_bytes(b"second distinct synthetic fixture")
    digest = sha256(source.read_bytes()).hexdigest()
    truth_hash = save(tmp_path / "second.json", dict(
        schema="pc-bench-page-truth-v1", annotation_status="synthetic_contract",
        source_sha256=digest, coordinate_space="canonical_column_v",
        entries=[entry(i * 30, "a") for i in range(8)]))
    manifest["dictionaries"].append(dict(
        id="book2", split="test", license="synthetic", provenance="fixture",
        language="latin", layout="vertical",
        pages=[dict(id="page1", source_sha256=digest, truth_sha256=truth_hash,
                    source_file=source.name, truth_file="second.json")]))
    run["manifest_sha256"] = save(mp, manifest)
    run["pages"].append(dict(dictionary_id="book2", page_id="page1",
        source_sha256=digest, coordinate_space="canonical_column_v", status="failed", entries=[]))
    save(rp, run)
    report = evaluate(mp, rp, tolerance=2)
    assert report["per_dictionary"]["book2"]["recall"] == 0
    assert report["per_language"]["latin"]["failed_pages"] == 1
    assert report["per_layout"]["vertical"]["fn"] == 8
    assert report["pooled"]["recall"] == .2
    assert report["pooled"]["median_abs_delta_v"] == .5
    assert report["pooled"]["p95_abs_delta_v"] == 1
    assert report["pooled"]["all_prediction_exact_rate"] == .333333


@pytest.mark.parametrize("fault", ["duplicate_json_key", "bad_model_digest", "failed_with_entries",
                                    "missing_coordinate", "negative_coordinate"])
def test_invalid_metadata_cannot_be_scored(tmp_path, fault):
    mp, rp, _, run = fixture(tmp_path)
    if fault == "duplicate_json_key":
        rp.write_text('{"schema":"duplicate",' + rp.read_text(encoding="utf-8")[1:], encoding="utf-8")
    else:
        if fault == "bad_model_digest":
            run["model_sha256"] = "unknown"
        elif fault == "failed_with_entries":
            run["pages"][0]["status"] = "failed"
        elif fault == "missing_coordinate":
            del run["pages"][0]["entries"][0]["v"]
        elif fault == "negative_coordinate":
            run["pages"][0]["entries"][0]["v"] = -1
        save(rp, run)
    with pytest.raises(ValueError):
        evaluate(mp, rp)


def test_paired_comparison_keeps_regressions_visible(tmp_path):
    from picture_capture.quality.pc_bench import compare_runs

    mp, rp, manifest, baseline = fixture(tmp_path)
    source = tmp_path / "second.bin"
    source.write_bytes(b"second synthetic source")
    digest = sha256(source.read_bytes()).hexdigest()
    truth_hash = save(tmp_path / "second.json", dict(
        schema="pc-bench-page-truth-v1", annotation_status="synthetic_contract",
        source_sha256=digest, coordinate_space="canonical_column_v",
        entries=[entry(i * 30, "a") for i in range(8)]))
    manifest["dictionaries"][0]["pages"].append(dict(
        id="page2", source_sha256=digest, truth_sha256=truth_hash,
        source_file=source.name, truth_file="second.json"))
    baseline["manifest_sha256"] = save(mp, manifest)
    baseline["pages"].append(dict(dictionary_id="book1", page_id="page2",
        source_sha256=digest, coordinate_space="canonical_column_v", status="failed", entries=[]))
    save(rp, baseline)
    candidate = json.loads(rp.read_text(encoding="utf-8"))
    candidate["revision"] = "d" * 40
    candidate["pages"][0].update(status="failed", entries=[])
    candidate["pages"][1].update(status="ok", entries=[entry(i * 30, "a") for i in range(8)])
    cp = tmp_path / "candidate.json"
    save(cp, candidate)
    report = compare_runs(mp, rp, cp)
    assert report["schema"] == "pc-bench-comparison-v1"
    assert report["delta"]["pooled"]["recall"] == .6
    assert report["newly_failed_pages"] == report["recovered_pages"] == 1
    assert report["pages_with_regression_signals"] == 1
    assert report["per_page"][0]["regression_signals"] == ["fn", "end_to_end_edits", "failed_pages", "exact_text"]
    assert report["per_page"][0]["delta"]["matched_cer"] is None
    assert report["per_page"][1]["delta"]["fn"] == -8
    assert report["baseline"]["revision"] != report["candidate"]["revision"]
    assert "𠯩" not in json.dumps(report, ensure_ascii=False)


def test_page_details_are_opt_in_and_keep_default_report(tmp_path):
    mp, rp, _, _ = fixture(tmp_path)
    plain = evaluate(mp, rp)
    detailed = evaluate(mp, rp, page_details=True)
    row = detailed.pop("per_page")[0]
    assert detailed == plain
    assert row.pop("dictionary_id") == "book1"
    assert row.pop("page_id") == "page1"
    assert row == plain["pooled"]


@pytest.mark.parametrize("fault", ["coverage", "manifest", "source"])
def test_paired_comparison_refuses_incomplete_or_mismatched_candidate(tmp_path, fault):
    from picture_capture.quality.pc_bench import compare_runs
    mp, rp, _, candidate = fixture(tmp_path)
    cp = tmp_path / "candidate.json"
    if fault == "coverage":
        candidate["pages"].clear()
    elif fault == "manifest":
        candidate["manifest_sha256"] = "0" * 64
    else:
        candidate["pages"][0]["source_sha256"] = "0" * 64
    save(cp, candidate)
    with pytest.raises(ValueError):
        compare_runs(mp, rp, cp)
