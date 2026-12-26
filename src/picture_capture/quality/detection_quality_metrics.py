"""Pure, source-neutral headword marker matching and accuracy metrics.

A fixture-level regression is NOT evidence of end-to-end scan accuracy.
All rows are (canonical_column, canonical_reading_axis_y) tuples.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence

from .ordered_marker_matching import match_ordered_markers

MATCHING_ALGORITHM = "ordered_max_cardinality_min_delta_v1"
METRIC_CONTRACT = "picture-capture-headword-quality-v1"


def match_sorted_marker_rows(
    predicted: Sequence[tuple[int, int]],
    reference: Sequence[tuple[int, int]],
    tolerance: int,
) -> list[tuple[int, int]]:
    """Align canonical, already sorted rows without looking at their text."""
    if tolerance < 0:
        raise ValueError("matching tolerance must be nonnegative")
    if not len(predicted) or not len(reference):
        return []
    if (type(tolerance) is not int
            or any(type(col) is not int or type(v) is not int for col, v in predicted)
            or any(type(col) is not int or type(v) is not int for col, v in reference)):
        # Keep the historical numeric compatibility path outside the canonical
        # integer coordinate contract (including fractional tolerances).
        edges = (
            (abs(y - ry), pi, ri)
            for pi, (col, y) in enumerate(predicted)
            for ri, (rcol, ry) in enumerate(reference)
            if col == rcol and abs(y - ry) <= tolerance
        )
    else:
        by_column = {}
        for ri, (col, v) in enumerate(reference):
            by_column.setdefault(col, []).append((v, ri))
        for rows in by_column.values():
            rows.sort()

        def candidate_edges():
            # Retain original reference indices, including duplicate V values.
            # Only enumerate the inclusive same-column tolerance window.
            for pi, (col, y) in enumerate(predicted):
                rows = by_column.get(col, ())
                start = bisect_left(rows, (y - tolerance, -1))
                end = bisect_right(rows, (y + tolerance, len(reference)))
                for position in range(start, end):
                    v, ri = rows[position]
                    yield abs(y - v), pi, ri

        edges = candidate_edges()
    return match_ordered_markers(len(predicted), len(reference), edges)


def marker_metrics(
    predicted: Sequence[tuple[int, int]],
    reference: Sequence[tuple[int, int]],
    tolerance: int,
) -> dict[str, object]:
    """Maximize TP under same-column and monotone reading order, then minimize Y error.

    Empty/empty yields P=R=F1=1 and exact=True for compatibility with the
    established benchmark; absence of *verified ground truth* must be handled
    by the caller rather than pretending an empty reference is verified.
    """
    if tolerance < 0:
        raise ValueError("matching tolerance must be nonnegative")
    pred = sorted((int(col), int(y)) for col, y in predicted)
    ref = sorted((int(col), int(y)) for col, y in reference)
    pairs = match_sorted_marker_rows(pred, ref, tolerance)
    matched_pred = {pi for pi, _ in pairs}
    matched_ref = {ri for _, ri in pairs}
    offsets = sorted(abs(pred[pi][1] - ref[ri][1]) for pi, ri in pairs)
    tp = len(pairs)
    fp, fn = len(pred) - tp, len(ref) - tp
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "predicted": len(pred),
        "reference": len(ref),
        "matched": tp,
        "matching_algorithm": MATCHING_ALGORITHM,
        "unmatched_predicted": [row for i, row in enumerate(pred) if i not in matched_pred],
        "unmatched_reference": [row for i, row in enumerate(ref) if i not in matched_ref],
        "false_positive": fp,
        "false_negative": fn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
        "exact": fp == 0 and fn == 0,
        # Preserve legacy upper-median and nearest-rank P95 output semantics.
        "median_abs_delta_v": offsets[len(offsets) // 2] if offsets else None,
        "p95_abs_delta_v": (
            offsets[min(len(offsets) - 1, round((len(offsets) - 1) * 0.95))]
            if offsets else None
        ),
    }


def pooled_counts(tp: int, fp: int, fn: int) -> dict[str, float | int]:
    """Compute MICRO-average accuracy from counts; never macro-average page F1."""
    if min(tp, fp, fn) < 0:
        raise ValueError("TP, FP and FN must not be negative")
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
    }
