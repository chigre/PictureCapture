"""Indexed canonical edge generation must preserve the exact pair contract."""
import random

import pytest

from picture_capture.quality.detection_quality_metrics import match_sorted_marker_rows
from picture_capture.quality.ordered_marker_matching import match_ordered_markers


def _reference_pairs(pred, ref, tolerance):
    edges = ((abs(y - v), pi, ri) for pi, (col, y) in enumerate(pred)
             for ri, (rcol, v) in enumerate(ref)
             if col == rcol and abs(y - v) <= tolerance)
    return match_ordered_markers(len(pred), len(ref), edges)


@pytest.mark.parametrize("ordered", [True, False])
def test_indexed_windows_match_all_pairs(ordered):
    rng = random.Random(20261226)
    for _ in range(500):
        pred = [(rng.randrange(4), rng.randrange(-10, 30)) for _ in range(rng.randrange(25))]
        ref = [(rng.randrange(4), rng.randrange(-10, 30)) for _ in range(rng.randrange(25))]
        if ordered:
            pred.sort()
            ref.sort()
        tolerance = rng.randrange(10)
        assert match_sorted_marker_rows(pred, ref, tolerance) == _reference_pairs(pred, ref, tolerance)


def test_inclusive_windows_duplicate_positions_and_large_integers():
    v = 10**30
    pred = [(0, v), (0, v), (1, v)]
    ref = [(0, v - 2), (0, v + 2), (0, v + 3), (1, v + 2)]
    assert match_sorted_marker_rows(pred, ref, 2) == [(0, 0), (1, 1), (2, 3)]
    assert match_sorted_marker_rows(pred, ref, 0) == []


def test_fractional_legacy_coordinate_path():
    pred = [(0, 1.25), (0, 4.5)]
    ref = [(0, 1.5), (0, 4.75)]
    assert match_sorted_marker_rows(pred, ref, .25) == _reference_pairs(pred, ref, .25)
    assert match_sorted_marker_rows([(0, 1)], [(0, 2)], 1.0) == [(0, 0)]


def test_large_disjoint_columns_without_quadratic_scan():
    pred = [(0, i) for i in range(10_000)]
    ref = [(1, i) for i in range(10_000)]
    assert match_sorted_marker_rows(pred, ref, 0) == []
