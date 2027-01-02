"""Derived controls for the fixed-geometry existing-marker diagnostic.

These mirror top_edge._refine_existing_marker_once for a validated marker.
They describe effective inputs, not an accuracy prediction or an automatic
parameter recommendation. Keep parity tests with the actual leaf.
"""
from __future__ import annotations


def manual_effective_controls(row, settings):
    """Return comparable controls for the SAME fixed marker geometry.

    Equal dictionaries imply equal derived numeric controls, not equivalence
    across different geometries or automatic drawing paths. Unequal values
    need not change the outcome. A zero shift budget short-circuits the leaf.
    """
    height = row["line_height"]
    width = row["column_right"] - row["column_left"]
    max_ratio = max(0., min(1.5, float(settings.separator_y_max_shift_ratio)))
    max_shift = max(0, round(int(height) * max_ratio))
    if max_shift == 0:
        return {"max_shift_px": 0}
    min_gap = max(1, int(settings.paddle_separator_safety_px))
    excluded = min(max(0, int(settings.paddle_separator_column_margin)), width // 10)
    fraction = max(.10, min(1., float(settings.paddle_separator_roi_width_ratio) / 100.))
    anchor_width = max(12, min(round(width * fraction), max(20, round(height * 2.5))))
    anchor_width = min(anchor_width, row["column_right"] - row["x"])
    ratio = max(.05, min(.80, float(settings.paddle_separator_search_ratio)))
    radius = max(2, round(height * ratio))
    return {
        "max_shift_px": max_shift,
        "min_gap_px": min_gap,
        "edge_exclusion_px": excluded,
        "anchor_width_px": anchor_width,
        "scan_radius_px": max(max_shift, radius),
        "bridge_one_row": int(settings.paddle_separator_band_radius) > 0,
    }
