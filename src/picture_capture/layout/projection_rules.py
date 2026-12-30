"""Find printed rules that split or obscure projected whitespace on scans."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np


def ruled_gutters(
    body: np.ndarray,
    runs: Callable[[np.ndarray], list[tuple[int, int]]],
) -> list[tuple[int, int, int]]:
    """Return (left, right, center) from local gaps flanking a coherent stroke.

    On a tilted scan, a thin divider can sweep across the *entire* gutter.
    Whole-page whitespace then disappears. Measure the two text edges in
    each band before taking medians, rejecting stems and short table rules.
    """
    height, width = body.shape
    if height < 100 or width < 100:
        return []
    # A chapter can end far above the bottom of the scan. Count support
    # over printed content, while retaining a minimum span against short
    # table rules. Ignore isolated specks in the unused lower margin.
    printed = np.flatnonzero(body.mean(axis=1) >= .025)
    if printed.size and height * .5 <= printed[-1] < height * .9:
        height = int(printed[-1]) + 1
        body = body[:height]
    margin = round(width * 0.13)
    minimum = max(3, round(width * 0.004))
    max_rule = max(3, round(width * 0.012))
    bands = np.array_split(body, min(20, max(6, height // 65)))
    observations = []
    for index, band in enumerate(bands):
        density = band.mean(axis=0)
        for a, b in runs(density >= 0.80):
            if a < margin or b > width - margin or b - a > max_rule:
                continue
            # Include antialiasing and the small X movement within a band.
            while a > 0 and density[a - 1] > 0.08 and b - a <= max_rule:
                a -= 1
            while b < width and density[b] > 0.08 and b - a <= max_rule:
                b += 1
            if b - a > max_rule:
                continue
            before = np.flatnonzero(density[:a] > 0.04)
            after = np.flatnonzero(density[b:] > 0.04)
            if not before.size or not after.size:
                continue
            left, right = int(before[-1]) + 1, b + int(after[0])
            if min(a - left, right - b) >= minimum:
                observations.append(((a + b) // 2, index, left, right))

    # A track must span most of the page, with at most one vote per band.
    tracks: list[list[tuple[int, int, int, int]]] = []
    for observation in sorted(observations):
        if not tracks or observation[0] - tracks[-1][0][0] > max(6, width * 0.035):
            tracks.append([])
        tracks[-1].append(observation)
    result = []
    for track in tracks:
        if len({row[1] for row in track}) < 0.60 * len(bands):
            continue
        if len({row[1] for row in track}) != len(track):
            continue
        xs, indices, lefts, rights = np.asarray(track).T
        slope, intercept = np.polyfit(indices, xs, 1)
        residual = np.abs(xs - (slope * indices + intercept))
        if np.percentile(residual, 85) > max(3, width * 0.004):
            continue
        x = round(float(np.median(xs)))
        # Ragged line endings may overstate the gap in individual bands.
        left = round(float(np.percentile(lefts, 75)))
        right = round(float(np.percentile(rights, 25)))
        if left < x < right and right - left < width * 0.20:
            result.append((left, right, x))
    return result


def running_rule_bottom(ink: np.ndarray) -> int | None:
    """Follow a narrow, possibly tilted horizontal line across the page top."""
    height, width = ink.shape
    if width < 200 or height < 200:
        return None
    top = ink[:round(height * 0.11)]
    peaks = []
    for index, tile in enumerate(np.array_split(top, 24, axis=1)):
        density = tile.mean(axis=1)
        ys = np.flatnonzero(density >= 0.90)
        if 0 < ys.size <= max(5, height * 0.005):
            peaks.append((index, int(ys[-1])))
    if len(peaks) < 15:
        return None
    xs, ys = np.asarray(peaks).T
    slope, intercept = np.polyfit(xs, ys, 1)
    residual = np.abs(ys - (slope * xs + intercept))
    valid = residual <= max(2, height * 0.002)
    if valid.sum() < 15 or abs(slope) * 24 > height * 0.025:
        return None
    return int(ys[valid].max()) + 1
