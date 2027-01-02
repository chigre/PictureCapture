"""Exact production fusion edge parity, including the wider single-Han window."""
from dataclasses import replace
import random
from types import SimpleNamespace

import pytest

from picture_capture.models import Entry
from picture_capture.quality import ordered_marker_matching
from picture_capture.quality.detection_entry_fusion import fuse_detection_entries


def _single_han(word):
    return len(word) == 1 and "\u4e00" <= word <= "\u9fff"


def _expected_edges(ordinary, ocr, line_height, ratio):
    key = lambda entry: (entry.x // 100, entry.y, entry.x)
    left, right = sorted(ordinary, key=key), sorted(ocr, key=key)
    base = max(4, round(line_height * ratio))
    return [(abs(a.y - b.y), i, j) for i, a in enumerate(left)
            for j, b in enumerate(right)
            if a.x // 100 == b.x // 100
            and abs(a.y - b.y) <= (max(base, round(line_height * .55))
                                     if _single_han(b.word) else base)]


def _observed_edges(ordinary, ocr, line_height, ratio, monkeypatch):
    # Intercept the shared matcher at the actual production call. Run the
    # unchanged downstream fusion with deterministic, in-memory callbacks.
    captured = []
    native = ordered_marker_matching.match_ordered_markers

    def capture(n, m, edges):
        edges = list(edges)
        captured.append(edges)
        return native(n, m, edges)

    deps = dict(
        sort_entries_reading_order=lambda entries, *_: entries,
        _latent_review_rows=lambda *_: [],
        column_index_for_click=lambda x, *_: x // 100,
        _is_single_cjk_headword=_single_han,
        _review_candidate_hard_negative_level=lambda *_: "",
        _review_candidate_to_entry=lambda *_: None,
        _review_candidate_hard_negative_consensus=lambda *_: False,
        _entry_with_fused_metadata=lambda ordinary, semantic, **_: replace(
            ordinary, word=semantic.word, ocr_source="combined:test"),
        _prefer_ocr_separator_position=lambda *_: (False, None, None),
        np=None, ImageOps=None, normalize_page_rgb=None,
    )
    with monkeypatch.context() as patch:
        patch.setattr(ordered_marker_matching, "match_ordered_markers", capture)
        result = fuse_detection_entries(
            ordinary, ocr, SimpleNamespace(source_to_canonical=lambda x, y: (x, y)),
            SimpleNamespace(character_height=line_height, paddle_alignment_y_tolerance_ratio=ratio),
            deps=deps,
        )
    assert len(captured) == 2 and captured[1] == []
    return captured[0], result


def test_inclusive_wide_window_duplicates_and_columns(monkeypatch):
    ordinary = [Entry(word="", x=15, y=100), Entry(word="", x=110, y=100)]
    ocr = [Entry(word="latin", x=20, y=112), Entry(word="甲", x=16, y=114),
           Entry(word="latin", x=17, y=114), Entry(word="乙", x=18, y=114),
           Entry(word="丙", x=115, y=114), Entry(word="丁", x=19, y=115)]
    edges, _ = _observed_edges(ordinary, ocr, 26, .45, monkeypatch)
    assert edges == _expected_edges(ordinary, ocr, 26, .45)
    assert len(edges) == 4


@pytest.mark.parametrize("ratio", [.25, .45, .55])
def test_random_production_alignment_edges_match_historical_order(ratio, monkeypatch):
    rng = random.Random(20261227)
    for _ in range(100):
        def entries():
            return [Entry(word=rng.choice(["甲", "乙", "latin", "字词", ""]),
                          x=rng.randrange(300), y=rng.randrange(400))
                    for _ in range(rng.randrange(1, 30))]
        ordinary, ocr = entries(), entries()
        height = rng.randrange(2, 100)
        expected = _expected_edges(ordinary, ocr, height, ratio)
        edges, _ = _observed_edges(ordinary, ocr, height, ratio, monkeypatch)
        assert edges == expected
