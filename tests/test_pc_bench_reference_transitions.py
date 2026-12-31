"""Paired geometry regressions cannot hide behind improved aggregate counts."""
from hashlib import sha256
from itertools import product
import json

import pytest

from picture_capture.quality.pc_bench import (
    _reference_transitions, compare_runs, evaluate, page_counts,
)


def entry(v, column=0, text=""):
    return dict(column=column, v=v, text=text)


def save(path, doc):
    raw = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


def run_fixture(root, truth, before, after, *, geometry=True):
    src = root / "scan.bin"
    src.write_bytes(b"synthetic contract, not scanned dictionary")
    digest = sha256(src.read_bytes()).hexdigest()
    truth_path = root / "truth.json"
    truth_digest = save(truth_path, dict(schema="pc-bench-page-truth-v1",
        annotation_status="synthetic_contract", source_sha256=digest,
        coordinate_space="canonical_column_v", entries=truth))
    manifest = root / "manifest.json"
    manifest_digest = save(manifest, dict(schema="pc-bench-manifest-v1", version="test",
        dataset_kind="synthetic_contract", dictionaries=[dict(id="book", split="test",
        license="synthetic", provenance="fixture", language="CJK", layout="horizontal",
        pages=[dict(id="page", source_sha256=digest, truth_sha256=truth_digest,
                    source_file=src.name, truth_file=truth_path.name)])]))
    paths = []
    for i, rows in enumerate((before, after)):
        path = root / f"pred{i}.json"
        doc = dict(schema="pc-bench-predictions-v1", manifest_sha256=manifest_digest,
                   revision=str(i+1)*40, config_sha256="b"*64, model_sha256="c"*64,
                   pages=[dict(dictionary_id="book", page_id="page", source_sha256=digest,
                       coordinate_space="canonical_column_v", status="failed" if rows is None else "ok",
                       entries=[] if rows is None else rows)])
        if geometry:
            doc["prediction_scope"] = "geometry_only"
        save(path, doc)
        paths.append(path)
    return manifest, *paths


def test_net_improvement_does_not_hide_newly_missed_reference(tmp_path):
    truth = [entry(v, text="啁𠯩") for v in (10, 30, 50, 70)]
    paths = run_fixture(tmp_path, truth, [entry(10), entry(30)],
                        [entry(30), entry(50), entry(70)])
    inputs = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    report = compare_runs(*paths, tolerance=2)
    assert report["delta"]["pooled"]["fn"] == -1
    assert report["pages_with_regression_signals"] == 1
    row = report["per_page"][0]
    assert row["regression_signals"] == ["newly_missed_reference"]
    assert row["reference_transitions"] == report["reference_transitions"] == dict(
        matched_both=1, missed_both=0, newly_matched=2, newly_missed=1,
        position_improved=0, position_worsened=0, position_unchanged=1)
    assert report["delta"]["pooled"]["matched_cer"] is None
    assert "啁𠯩" not in json.dumps(report, ensure_ascii=False)
    assert str(tmp_path) not in json.dumps(report)
    assert inputs == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_equal_median_and_p95_do_not_hide_worsened_matched_reference(tmp_path):
    truth = [entry(v, text="字") for v in (10, 30, 50)]
    paths = run_fixture(tmp_path, truth, [entry(11), entry(32), entry(50)],
                        [entry(12), entry(31), entry(50)])
    report = compare_runs(*paths, tolerance=2)
    assert report["delta"]["pooled"]["median_abs_delta_v"] == 0
    assert report["delta"]["pooled"]["p95_abs_delta_v"] == 0
    assert report["per_page"][0]["regression_signals"] == ["matched_reference_position_worsened"]
    assert report["reference_transitions"] == dict(matched_both=3, missed_both=0,
        newly_matched=0, newly_missed=0, position_improved=1, position_worsened=1,
        position_unchanged=1)


@pytest.mark.parametrize("before,after,newly_missed,newly_matched,missed_both", [
    ([entry(10)], None, 1, 0, 1),
    (None, [entry(10)], 0, 1, 1),
    (None, None, 0, 0, 2),
    ([], [], 0, 0, 2),
    ([entry(10)], [entry(30)], 1, 1, 0),
])
def test_failed_empty_and_swapped_matches_are_not_excluded(tmp_path, before, after,
                                                           newly_missed, newly_matched, missed_both):
    paths = run_fixture(tmp_path, [entry(10, text="甲"), entry(30, text="乙")], before, after)
    report = compare_runs(*paths, tolerance=0)
    transitions = report["reference_transitions"]
    assert transitions["newly_missed"] == newly_missed
    assert transitions["newly_matched"] == newly_matched
    assert transitions["missed_both"] == missed_both
    assert transitions["position_worsened"] == transitions["position_improved"] == 0
    assert report["newly_failed_pages"] == int(before is not None and after is None)
    assert report["recovered_pages"] == int(before is None and after is not None)
    assert report["delta"]["pooled"]["fn"] == newly_missed - newly_matched


def test_reference_order_not_prediction_order_and_same_column(tmp_path):
    truth = [entry(20, 1, "乙"), entry(20, 0, "甲"), entry(50, 0, "𠯩")]
    paths = run_fixture(tmp_path, truth, [entry(50), entry(20, 1)],
                        [entry(20), entry(49)])
    report = compare_runs(*paths, tolerance=1)
    assert report["reference_transitions"] == dict(matched_both=1, missed_both=0,
        newly_matched=1, newly_missed=1, position_improved=0, position_worsened=1,
        position_unchanged=0)
    assert report["per_page"][0]["regression_signals"] == [
        "newly_missed_reference", "matched_reference_position_worsened"]


def test_empty_truth_and_ordinary_evaluation_report_unchanged(tmp_path):
    paths = run_fixture(tmp_path, [], [], [entry(10)])
    report = compare_runs(*paths, tolerance=1)
    assert not any(report["reference_transitions"].values())
    assert report["per_page"][0]["regression_signals"] == ["fp"]
    plain = evaluate(paths[0], paths[1], tolerance=1, page_details=True)
    offsets = {}
    assert plain == evaluate(paths[0], paths[1], tolerance=1, page_details=True,
                             _alignment_by_page=offsets)
    assert offsets == {("book", "page"): []}
    assert "reference_transitions" not in plain


def test_full_text_still_geometry_first_and_preserves_unicode(tmp_path):
    paths = run_fixture(tmp_path, [entry(10, text="啁𠯩"), entry(30, text="café")],
                        [entry(10, text="wrong"), entry(30, text="café")],
                        [entry(11, text="啁𠯩"), entry(30, text="café")], geometry=False)
    report = compare_runs(*paths, tolerance=1)
    assert report["delta"]["pooled"]["exact_text"] == 1
    assert report["reference_transitions"]["position_worsened"] == 1
    assert report["reference_transitions"]["matched_both"] == 2
    assert "啁𠯩" not in json.dumps(report, ensure_ascii=False)


def test_duplicate_geometry_counts_each_reference_and_never_matches_by_text():
    truth = [entry(10, text="甲"), entry(10, text="乙"), entry(10, 1, "丙")]
    before, after = [], []
    a = page_counts([entry(10, text="甲")], truth, 0, _reference_offsets=before)
    b = page_counts([entry(10, text="乙")], truth, 0, _reference_offsets=after)
    assert a["tp"] == b["tp"] == 1 and before == after == [0, None, None]
    assert _reference_transitions(before, after)["missed_both"] == 2


def test_transition_conservation_exhaustive_small_sequences():
    # Distinguish exact zero error from missing; both paired counts and
    # net FN/TP conservation must hold for every small alignment pattern.
    values = (None, 0, 1, 3)
    for a in product(values, repeat=3):
        for b in product(values, repeat=3):
            t = _reference_transitions(a, b)
            assert sum(t[k] for k in ("matched_both", "missed_both", "newly_matched", "newly_missed")) == 3
            assert t["matched_both"] + t["newly_missed"] == sum(x is not None for x in a)
            assert t["matched_both"] + t["newly_matched"] == sum(x is not None for x in b)
            assert sum(t[k] for k in ("position_improved", "position_worsened", "position_unchanged")) == t["matched_both"]
            assert t["newly_missed"] - t["newly_matched"] == b.count(None) - a.count(None)
    with pytest.raises(ValueError, match="coverage"):
        _reference_transitions([0], [0, None])


def test_per_dictionary_transition_summary_preserves_local_regressions(tmp_path):
    truth = [entry(v, text="甲") for v in (10, 30)]
    mp, bp, cp = run_fixture(tmp_path, truth, [entry(10)], [entry(30)])
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    source = tmp_path / "other.bin"
    source.write_bytes(b"second distinct synthetic contract")
    digest = sha256(source.read_bytes()).hexdigest()
    label = tmp_path / "other.json"
    label_digest = save(label, dict(schema="pc-bench-page-truth-v1",
        annotation_status="synthetic_contract", source_sha256=digest,
        coordinate_space="canonical_column_v", entries=truth))
    manifest["dictionaries"].append(dict(id="other", split="test",
        license="synthetic", provenance="fixture", language="CJK", layout="horizontal",
        pages=[dict(id="page", source_sha256=digest, truth_sha256=label_digest,
                    source_file=source.name, truth_file=label.name)]))
    manifest_digest = save(mp, manifest)
    for path, entries in ((bp, []), (cp, [entry(10), entry(30)])):
        run = json.loads(path.read_text(encoding="utf-8"))
        run["manifest_sha256"] = manifest_digest
        run["pages"].append(dict(dictionary_id="other", page_id="page",
            source_sha256=digest, coordinate_space="canonical_column_v",
            status="ok", entries=entries))
        save(path, run)
    report = compare_runs(mp, bp, cp, tolerance=0)
    assert report["delta"]["pooled"]["fn"] == -2
    books = report["reference_transitions_by_dictionary"]
    assert set(books) == {"book", "other"}
    assert books["book"]["reference_transitions"]["newly_missed"] == 1
    assert books["book"]["pages_with_regression_signals"] == 1
    assert books["book"]["pages_with_newly_missed_references"] == 1
    assert books["other"]["reference_transitions"]["newly_matched"] == 2
    assert books["other"]["pages_with_regression_signals"] == 0
    for name, total in report["reference_transitions"].items():
        assert total == sum(b["reference_transitions"][name] for b in books.values())
    assert sum(b["pages_with_regression_signals"] for b in books.values()) == report["pages_with_regression_signals"]
    assert "甲" not in json.dumps(report, ensure_ascii=False)


def test_transition_summary_counts_affected_pages_not_just_markers():
    from picture_capture.quality.pc_bench import _summarize_reference_transitions
    def row(book, before, after, signals):
        return dict(dictionary_id=book, reference_transitions=_reference_transitions(before, after),
                    regression_signals=signals)
    rows = [row("z", [0, 0, None], [None, 1, 0], ["newly_missed_reference"]),
            row("a", [None, 2], [0, 1], []),
            row("z", [0, 0], [None, None], ["fn"])]
    books = _summarize_reference_transitions(rows)
    assert list(books) == ["a", "z"]
    assert books["z"]["reference_transitions"]["newly_missed"] == 3
    assert books["z"]["pages_with_newly_missed_references"] == 2
    assert books["z"]["pages_with_position_worsening"] == 1
    assert books["a"]["reference_transitions"]["position_improved"] == 1
    assert books["a"]["pages_with_regression_signals"] == 0
    assert _summarize_reference_transitions(reversed(rows)) == books
    assert _summarize_reference_transitions([]) == {}
