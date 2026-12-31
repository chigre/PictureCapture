from __future__ import annotations

"""Observed character-height recovery for fallback Layout estimates.

Dense dictionary pages can make layout text boxes merge vertically, leaving the
reliable detector on its ``fallback=character_height`` projection path with an
underestimated page-height heuristic.  This module keeps the established
physical-row measurement as ordinary static logic: only an estimate already
marked for that fallback is eligible, and only ``character_height`` plus method
provenance may change.
"""

from dataclasses import replace
from typing import Any

import numpy as np
from PIL import Image, ImageOps


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    values = np.asarray(mask, dtype=bool)
    if values.ndim != 1 or values.size == 0:
        return []
    padded = np.pad(values.astype(np.int8), (1, 1), constant_values=0)
    changes = np.diff(padded)
    starts = np.flatnonzero(changes == 1)
    ends = np.flatnonzero(changes == -1)
    return [(int(a), int(b)) for a, b in zip(starts, ends) if b > a]


def _fill_tiny_vertical_gaps(active: np.ndarray, maximum_gap: int = 1) -> np.ndarray:
    result = np.asarray(active, dtype=bool).copy()
    if maximum_gap <= 0 or result.size < 3:
        return result
    false_runs = _runs(~result)
    for start, end in false_runs:
        if start > 0 and end < result.size and end - start <= maximum_gap:
            result[start:end] = True
    return result


def _paired_strip_height(
    ink: np.ndarray,
    starts: list[int],
    column_width: int,
    seed: int,
    center: float,
) -> tuple[int, dict[str, float | int]] | None:
    """Verify noisy row fronts against independent ink at the far side.

    A mixture of short and tall scripts can make a single projection too
    variable to trust. Require aligned tops AND bottoms in disjoint strips,
    then agreement between physical columns. Never pool staggered row tops.
    """
    if len(starts) < 2 or center <= 1.22 * seed or column_width < 8 * center:
        return None
    width = round(.42 * column_width)
    tolerance = max(1, round(.12 * center))

    def bands(strip: np.ndarray) -> list[tuple[int, int]]:
        active = strip.sum(axis=1) >= max(2, round(.003 * strip.shape[1]))
        return [(a, b) for a, b in _runs(_fill_tiny_vertical_gaps(active))
                if max(6, round(.65 * seed)) <= b - a <= round(2.1 * seed)]

    measured: list[float] = []
    medians = []
    previous_end = 0
    for left in sorted(int(x) for x in starts):
        right = left + column_width
        if left < previous_end or right > ink.shape[1]:
            return None
        previous_end = right
        front = bands(ink[:, left:left + width])
        back = bands(ink[:, left + column_width // 2:right])
        if min(len(front), len(back)) < 8:
            continue
        # Monotone one-to-one join, linear in the number of bands.
        samples = []
        j = 0
        for top, bottom in front:
            while j < len(back) and back[j][0] < top - tolerance:
                j += 1
            if j == len(back):
                break
            a, b = back[j]
            if abs(a - top) <= tolerance and abs(b - bottom) <= tolerance:
                samples.append(((bottom - top) + (b - a)) / 2)
                j += 1
        if len(samples) < max(8, .35 * len(front)):
            continue
        median = float(np.median(samples))
        if abs(median - center) > tolerance:
            return None
        low, high = np.percentile(samples, [10, 90])
        if high - low > max(4.0, median * .18):
            continue
        # Require a repeated ordinary-row cadence in this column. Sparse
        # isolated titles cannot establish a new scale by themselves.
        gaps = np.diff([(a + b) / 2 for a, b in front])
        regular = gaps[(gaps >= median * 1.08) & (gaps <= median * 1.65)]
        if len(regular) < max(6, .4 * len(gaps)):
            continue
        pitch = float(np.median(regular))
        if np.count_nonzero(np.abs(regular - pitch) <= .12 * pitch) < 6:
            continue
        medians.append(median)
        measured.extend(samples)

    if len(medians) < 2 or max(medians) - min(medians) > tolerance:
        return None
    median = float(np.median(measured))
    low, high = np.percentile(measured, [10, 90])
    spread = float(high - low)
    if spread > max(4.0, median * .18):
        return None
    return round(median), {
        "samples": len(measured), "median": median, "spread": spread,
        "paired_columns": len(medians),
    }


def observed_character_height(
    image: Image.Image,
    settings: Any,
    estimate: Any,
    backend: Any,
) -> tuple[int | None, dict[str, float | int]]:
    """Estimate ordinary glyph-ink height from physical row-projection bands."""
    source = image.convert("RGB")
    gray = np.asarray(ImageOps.grayscale(source), dtype=np.uint8)
    ink = backend.analysis_ink_mask(gray, settings)
    if ink.ndim != 2 or ink.size == 0 or not np.any(ink):
        return None, {"samples": 0}

    height, width = ink.shape
    current = max(1, int(getattr(estimate, "character_height", 1) or 1))
    top = max(0, min(height - 1, int(getattr(estimate, "start_y", 0) or 0)))
    bottom = max(top + 1, min(height, int(getattr(estimate, "bottom_y", height) or height)))
    column_width = max(24, int(getattr(estimate, "column_width", width) or width))
    starts = list(getattr(estimate, "column_starts", ()) or ())
    if not starts:
        count = max(1, int(getattr(estimate, "columns", 1) or 1))
        x0 = max(0, int(getattr(estimate, "manual_x", 0) or 0))
        gutter = max(0, int(getattr(estimate, "gutter", 0) or 0))
        starts = [x0 + index * (column_width + gutter) for index in range(count)]

    # Same broad leading domain used by Page Design.  It is wide enough to make
    # row presence robust while still avoiding ragged line endings.
    leading_width = max(
        24,
        min(column_width, max(round(column_width * 0.42), round(current * 7.0), 96)),
    )

    lower = max(6, int(round(current * 0.65)))
    upper = max(lower + 2, int(round(current * 2.10)))
    heights: list[int] = []
    bands_by_column = []
    for raw_left in starts:
        left = max(0, min(width - 1, int(raw_left)))
        right = max(left + 1, min(width, left + leading_width))
        strip = ink[top:bottom, left:right]
        if strip.size == 0:
            continue
        row_ink = np.asarray(strip, dtype=np.uint8).sum(axis=1)
        threshold = max(2, int(round(strip.shape[1] * 0.003)))
        active = _fill_tiny_vertical_gaps(row_ink >= threshold, 1)
        bands = [(0, a, strip.shape[1], b) for a, b in _runs(active) if b - a >= 6]
        bands_by_column.append(bands)
        for _, y0, _, y1 in bands:
            run_height = int(y1 - y0)
            if lower <= run_height <= upper:
                heights.append(run_height)

    if len(heights) < 8:
        # Cropped pages and large print break the page-height seed. Only
        # broaden it if repeated, regularly spaced ink bands support the
        # new scale independently within columns. Never pool staggered tops.
        from .textbox_leading import estimate_row_padding_from_boxes

        candidates = [b - a for bands in bands_by_column for _, a, _, b in bands]
        if len(candidates) < 8:
            return None, {"samples": len(heights)}
        typical = round(float(np.median(candidates)))
        padding, _ = estimate_row_padding_from_boxes(bands_by_column, typical)
        if padding is None:
            return None, {"samples": len(heights)}
        heights = candidates

    values = np.asarray(heights, dtype=float)
    center = float(np.median(values))
    deviation = np.abs(values - center)
    mad = float(np.median(deviation)) if deviation.size else 0.0
    tolerance = max(2.0, 3.5 * mad)
    kept = values[deviation <= tolerance]
    if kept.size < 8:
        return None, {"samples": int(kept.size), "median": center, "mad": mad}

    center = float(np.median(kept))
    q10, q90 = (float(v) for v in np.percentile(kept, [10, 90]))
    spread = q90 - q10
    if center <= 0 or spread > max(4.0, center * 0.18):
        # Marker diameter and lane checks depend on the physical text
        # scale. Do not retune indentation-only or transformed profiles.
        if (getattr(settings, "layout_transform", "identity") == "identity"
                and getattr(settings, "profile_allow_marker_prefix", False)
                and getattr(settings, "profile_symbol_inventory_enabled", False)
                and getattr(settings, "profile_symbol_inventory_version", 0) >= 1
                and str(getattr(settings, "profile_entry_marker_symbols", "") or "").strip()):
            paired = _paired_strip_height(ink[top:bottom], starts, column_width, current, center)
            if paired is not None:
                return paired
        return None, {
            "samples": int(kept.size),
            "median": center,
            "spread": spread,
        }

    return max(1, int(round(center))), {
        "samples": int(kept.size),
        "median": center,
        "spread": spread,
    }


def apply_character_height_fallback(
    image: Image.Image,
    settings: Any,
    estimate: Any,
    backend: Any,
) -> Any:
    """Apply the established fallback correction without mutating raw estimates."""
    method = str(getattr(estimate, "method", "") or "")
    # Reliability fusion can serialize several fallbacks in a single segment,
    # e.g. "fallback=gutter,character_height". A substring check for
    # "fallback=character_height" silently skipped the observed-height repair.
    fallback_fields = {
        field.strip()
        for segment in method.split("+")
        if segment.startswith("fallback=")
        for field in segment.partition("=")[2].split(",")
    }
    # A projection-only page has no independent Paddle character-height
    # measurement, even though its method carries no "fallback=..." token.
    # Otherwise the old 0.8%-of-page-height guess could still enter per-page
    # auto layout unchanged when Paddle is unavailable.
    projection_only = (
        method.startswith("reliable_fusion+projection_only")
        or method == "projection_fallback"
    )
    if "character_height" not in fallback_fields and not projection_only:
        return estimate

    observed, stats = observed_character_height(
        image,
        settings,
        estimate,
        backend,
    )
    if observed is None:
        return estimate

    current = max(1, int(getattr(estimate, "character_height", 1) or 1))
    ratio = float(observed) / float(current)
    # Small differences are harmless and should not churn page parameters.
    if 0.82 <= ratio <= 1.22:
        return estimate

    updated = replace(estimate, character_height=int(observed))
    updated.method = (
        f"{method}+observed_character_height={int(observed)}"
        f"(n={int(stats.get('samples', 0))})"
    )
    return updated


__all__ = ["apply_character_height_fallback", "observed_character_height"]
