"""Unsorted latent OCR evidence must retain its candidate identity."""
from dataclasses import replace
import random
from types import SimpleNamespace

import pytest

from picture_capture.models import Entry
from picture_capture.quality import ordered_marker_matching
from picture_capture.quality.detection_entry_fusion import fuse_detection_entries


@pytest.mark.parametrize("fractional", [False, True])
def test_latent_windows_preserve_original_edges_and_rank_remapping(monkeypatch, fractional):
    rng = random.Random(20261227)
    native = ordered_marker_matching.match_ordered_markers
    for _ in range(100):
        ordinary = [Entry(word="", x=rng.randrange(300), y=rng.randrange(400))
                    for _ in range(rng.randrange(1, 30))]
        # One accepted OCR marker ensures at least one ordinary row is matched.
        first = ordinary[0]
        ocr = [Entry(word="accepted", x=first.x, y=first.y)]
        latent = [({"id": i}, rng.randrange(3), rng.randrange(400))
                  for i in range(rng.randrange(1, 40))]
        if fractional:
            candidate, col, v = latent[0]
            latent[0] = (candidate, col, v + .25)
        rng.shuffle(latent)
        ordered = sorted(ordinary, key=lambda e: (e.x // 100, e.y, e.x))
        rank_order = sorted(range(len(latent)), key=lambda i: (latent[i][1], latent[i][2], i))
        rank = {old: i for i, old in enumerate(rank_order)}
        captured = []
        matched = []

        def capture(n, m, edges):
            edges = list(edges)
            captured.append(edges)
            result = native(n, m, edges)
            matched.append(result)
            return result

        deps = dict(
            sort_entries_reading_order=lambda entries, *_: entries,
            _latent_review_rows=lambda *_: latent,
            column_index_for_click=lambda x, *_: x // 100,
            _is_single_cjk_headword=lambda *_: False,
            _review_candidate_hard_negative_level=lambda *_: "",
            _review_candidate_to_entry=lambda row: Entry(
                word=str(row["id"]), x=0, y=0, confidence=.9),
            _review_candidate_hard_negative_consensus=lambda *_: False,
            _entry_with_fused_metadata=lambda ordinary, semantic, **_: replace(
                ordinary, word=semantic.word, ocr_source="combined:test"),
            _prefer_ocr_separator_position=lambda *_: (False, None, None),
            np=None, ImageOps=None, normalize_page_rgb=None,
        )
        with monkeypatch.context() as patch:
            patch.setattr(ordered_marker_matching, "match_ordered_markers", capture)
            fuse_detection_entries(
                ordinary, ocr, SimpleNamespace(source_to_canonical=lambda x, y: (x, y)),
                SimpleNamespace(character_height=26, paddle_alignment_y_tolerance_ratio=.45),
                deps=deps,
            )
        assert len(captured) == 2
        excluded = dict(matched[0])
        assert captured[1] == [
            (abs(int(v) - e.y), i, rank[j])
            for i, e in enumerate(ordered) if i not in excluded
            for j, (_, col, v) in enumerate(latent)
            if col == e.x // 100 and abs(int(v) - e.y) <= 12
        ]
