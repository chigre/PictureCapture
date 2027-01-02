"""Preserve legacy OCR metadata attribution while bounding nearby matching."""
from __future__ import annotations

import random
from types import SimpleNamespace

from picture_capture.models import Entry
from picture_capture.ui import review_selection_workflow as selection


def _legacy_matches(entries, meta):
    """The pre-index greedy matching contract, including source-order ties."""
    used = set()
    result = []
    for entry in entries:
        best = None
        best_distance = None
        for i, item in enumerate(meta):
            if i in used:
                continue
            try:
                x = int(item.get("x", entry.x))
                y = int(item.get("y", entry.y))
            except (TypeError, ValueError):
                continue
            if abs(x - entry.x) > 12:
                continue
            word = str(item.get("word", ""))
            penalty = 0 if not entry.word or not word or entry.word.casefold() == word.casefold() else 12
            distance = abs(y - entry.y) + penalty
            if distance <= 18 and (best_distance is None or distance < best_distance):
                best, best_distance = i, distance
        if best is not None:
            used.add(best)
        result.append(None if best is None else meta[best]["candidate_id"])
    return result


def _restore(entries, meta, candidates=()):
    app = SimpleNamespace(project=True, current_page=True, entries=entries)
    selection._restore_entry_ocr_metadata(
        app, SimpleNamespace(ocr_cache_root=None, json=None),
        {"final_entries": list(meta), "review_candidates": list(candidates)},
    )
    return [entry.candidate_id or None for entry in entries]


def test_metadata_match_has_exact_greedy_parity_for_dense_mixed_rows():
    for seed in range(8):
        rng = random.Random(seed)
        words = ["啁𠯩", "TWÖ", "twö", "", "甲", "MIX"]
        entries = [Entry(rng.choice(words), rng.randrange(-30, 150), rng.randrange(-60, 250))
                   for _ in range(160)]
        meta = []
        for i in range(280):
            item = {"x": str(rng.randrange(-45, 165)), "y": rng.randrange(-80, 270),
                    "word": rng.choice(words), "candidate_id": str(i)}
            if i % 17 == 0:
                item.pop("x")
            if i % 23 == 0:
                item.pop("y")
            if i % 29 == 0:
                item["y"] = "bad"
            if i % 31 == 0:
                item["x"] = None
            meta.append(item)
        assert _restore(entries, meta) == _legacy_matches(entries, meta)


def test_metadata_match_distance_boundaries_original_ties_and_unique_assignment():
    entries = [Entry("啁𠯩", -13, -19), Entry("啁𠯩", -13, -19),
               Entry("different", 100, 100), Entry("unmatched", 900, 900)]
    meta = [
        {"x": -1, "y": -1, "word": "啁𠯩", "candidate_id": "first", "confidence": .71},
        {"x": -25, "y": -37, "word": "啁𠯩", "candidate_id": "second", "confidence": .82},
        {"x": -26, "y": -19, "word": "啁𠯩", "candidate_id": "outside"},
        {"x": 100, "y": 106, "word": "other", "candidate_id": "penalty-boundary", "manually_selected": True},
        {"x": 900, "y": 907, "word": "other", "candidate_id": "outside-y"},
    ]
    assert _restore(entries, meta) == _legacy_matches(entries, meta) == [
        "first", "second", "penalty-boundary", None,
    ]
    assert entries[0].confidence == .71 and entries[1].confidence == .82
    assert entries[2].manually_selected


def test_malformed_optional_numeric_coordinates_do_not_abort_valid_metadata():
    entries = [Entry("literal�𠯩", 5, 6)]
    meta = [
        {"x": float("inf"), "y": 6, "candidate_id": "broken"},
        {"x": 5, "y": float("-inf"), "candidate_id": "broken-y"},
    ]
    candidates = [{"source_x": 5, "source_y": 6, "word": "literal�𠯩", "candidate_id": "valid",
                   "confidence": .93, "final_engine": "paddle", "issue_types": ["low", "order"], "score": .5}]
    assert _restore(entries, meta, candidates) == ["valid"]
    assert entries[0].confidence == .93
    assert entries[0].issue_type == "low,order"
    assert entries[0].parser_score == .5


def test_dense_column_only_considers_local_metadata_for_each_entry():
    probes = 0

    class CountedRow(dict):
        def get(self, key, *args):
            nonlocal probes
            if key == "word":
                probes += 1
            return super().get(key, *args)

    entries = [Entry(f"字{i}", 80, 30 * i) for i in range(360)]
    meta = [CountedRow(x=80, y=e.y, word=e.word, candidate_id=str(i))
            for i, e in enumerate(entries)]
    assert _restore(entries, meta) == [str(i) for i in range(len(entries))]
    # Different rows in the same dictionary column are not eligible. Do
    # not rescan every remaining row's spelling for every PDIC marker.
    assert probes <= 3 * len(entries)


def test_optional_score_overflow_or_nonfinite_cannot_interrupt_other_rows():
    import math
    invalid = [None, 10**400, float("inf"), float("-inf"), float("nan"),
               "Infinity", "-Infinity", "nan", "bad", [], {}]
    entries = [Entry(str(i), 5, i*40) for i in range(len(invalid)+1)]
    meta = [{"x": e.x, "y": e.y, "word": e.word, "candidate_id": str(i),
             "confidence": invalid[i], "parser_score": invalid[i]}
            for i,e in enumerate(entries[:-1])]
    meta.append({"x": entries[-1].x, "y": entries[-1].y, "word": entries[-1].word,
                 "candidate_id": "valid", "confidence": "0.83", "parser_score": 0.37})
    assert _restore(entries, meta) == [str(i) for i in range(len(invalid))] + ["valid"]
    assert all(e.confidence is None and e.parser_score is None for e in entries[:-1])
    assert math.isfinite(entries[-1].confidence) and entries[-1].confidence == .83
    assert entries[-1].parser_score == .37
