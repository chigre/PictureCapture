"""Detect ruled dictionary gutters even when the vertical line tilts.

This shared pixel-only primitive belongs to both column geometry inference
and later physical first-X measurement. It never edits the source image.
"""
from __future__ import annotations

import numpy as np


def gutter_divider_right_edge(
    ink: np.ndarray,
    *,
    body_top: int,
    body_bottom: int,
    corridor_left: int,
    corridor_right: int,
    reference: float,
) -> int | None:
    """Find a *slanted* printed divider in the inter-column gutter.

    Whole-page X-column persistence misses diagonal rules (e.g., a rule that
    drifts 7px from page top to bottom). Here we locate an almost-continuous
    single-pixel stroke in successive vertical tiles and require its X position
    to form one coherent track. Only a *gutter*, never legitimate word ink, is
    eligible. Return the right edge of that stroke plus a tiny safety margin.
    """
    if ink.ndim != 2 or ink.size == 0:
        return None
    height, width = ink.shape
    left = max(0, min(width, int(corridor_left)))
    right = max(left, min(width, int(corridor_right)))
    top = max(0, min(height, int(body_top)))
    bottom = max(top, min(height, int(body_bottom)))
    ref = max(6.0, float(reference))
    if right - left < max(8, round(ref * .45)) or bottom - top < ref * 8:
        return None

    tile = max(44, round(ref * 3.0))
    peaks: list[int] = []
    strong = []
    eligible = 0
    for y in range(top, bottom, tile):
        band = ink[y:min(bottom, y + tile), left:right]
        if band.shape[0] < tile * .42:
            continue
        eligible += 1
        density = np.asarray(band, dtype=np.uint8).mean(axis=0)
        peak = int(np.argmax(density))
        if density[peak] >= 0.80:
            end = peak + 1
            while end < len(density) and density[end] >= 0.15:
                end += 1
            if end - peak <= max(4, ref * 0.30):
                strong.append((y, left + end))
        if float(density[peak]) >= .50:
            peaks.append(left + peak)
    if eligible < 4 or len(peaks) < max(4, round(eligible * .55)):
        return None
    # A tilted line can move more than the median tolerance. Fit its
    # actual right edge, rejecting intermittent stems and incoherent peaks.
    if len(strong) >= max(4, eligible * 0.65):
        ys, edges = np.asarray(strong).T
        slope, intercept = np.polyfit(ys, edges, 1)
        valid = np.abs(edges - (ys * slope + intercept)) <= max(2, ref * 0.09)
        if valid.sum() >= max(4, eligible * 0.60) and abs(slope) <= 0.04:
            return min(right, int(edges[valid].max()) + 1)
    values = np.asarray(peaks, dtype=float)
    center = float(np.median(values))
    inliers = values[np.abs(values - center) <= max(4.0, ref * .18)]
    if len(inliers) < max(4, round(eligible * .50)):
        return None
    return int(max(inliers)) + max(2, round(ref * .10))


def exclude_crossing_divider(
    page_ink: np.ndarray, previous_right: int, left: int, top: int, reference: float,
) -> None:
    """Clear only a proven divider crossing into the next projection strip.

    The caller owns a disposable binary analysis mask. Coordinates, source
    pixels and the column origins used for PDIC all remain unchanged.
    """
    ref = max(6, round(reference))
    if left - previous_right < ref * 0.5:
        return
    start = max(previous_right, left - 3 * ref)
    stop = min(page_ink.shape[1], left + ref)
    strip = page_ink[top:, start:stop]
    if strip.shape[0] < ref * 10 or strip.shape[1] < ref:
        return
    tile = max(24, ref * 2)
    points = []
    for y in range(0, len(strip) - tile + 1, tile):
        density = strip[y:y + tile].mean(axis=0)
        dark = np.flatnonzero(density >= 0.82)
        if not dark.size or dark[-1] - dark[0] > ref * 0.35:
            continue
        points.append((y + tile // 2, int(dark[0]), int(dark[-1])))
    if len(points) < max(5, len(strip) / tile * 0.65):
        return
    ys, lo, hi = np.asarray(points).T
    centers = (lo + hi) / 2
    slope, intercept = np.polyfit(ys, centers, 1)
    tolerance = max(2, ref * 0.10)
    residual = np.abs(ys * slope + intercept - centers)
    if (abs(slope) > 0.04 or np.percentile(residual, 90) > tolerance
            or np.median(centers) + start >= left or hi.max() + start < left - tolerance):
        return
    radius = round(np.median(hi - lo) / 2 + tolerance + 1)
    # Avoid removing adjacent overhanging print. Only erase a narrow band
    # with a persistent peak and white space between it and the next glyph.
    for y in range(0, len(strip), ref):
        band = strip[y:y + ref]
        center = round(slope * (y + len(band) / 2) + intercept)
        a, b = max(0, center - radius), center + radius + 1
        if b <= a or b + 2 > strip.shape[1]:
            continue
        coverage = 0.65 if y < tile or y >= len(strip) - tile else 0.90
        if band[:, a:b].any(axis=1).mean() >= coverage and not band[:, b:b + 2].any():
            band[:, a:b] = False
