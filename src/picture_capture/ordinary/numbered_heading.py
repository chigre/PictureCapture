"""Column-local evidence for display rows with a small outer reference block."""
from __future__ import annotations

import numpy as np

from .visual import _runs


def _label_rows(ink: np.ndarray, scale: float) -> list[tuple[int, int]]:
    """Use the front independently of stains or a missing screen in the gutter."""
    front = ink[:, :round(5 * scale)]
    rows: list[tuple[int, int]] = []
    for start, stop in _runs(front.sum(axis=1) >= max(2, round(.16 * scale))):
        if rows and start - rows[-1][1] <= round(.15 * scale):
            rows[-1] = (rows[-1][0], stop)
        else:
            rows.append((start, stop))
    return rows


def _reference_block(row: np.ndarray, scale: float) -> bool:
    # Several small separated shapes near the outer edge, vertically inset
    # from the display type. A single blob or a full-height rule cannot vote.
    right = row[:, -round(3 * scale):]
    ys = np.flatnonzero(right.sum(axis=1) >= max(2, round(.12 * scale)))
    xs = right.sum(axis=0) >= 2
    return bool(
        ys.size and ys[0] >= .17 * len(row) and ys[-1] < .95 * len(row)
        and .5 * scale <= ys[-1] - ys[0] + 1 <= 1.05 * scale
        and xs.sum() >= .8 * scale and xs[-round(.8 * scale):].any()
        and len(_runs(xs)) >= 2
    )


def numbered_heading_rows(gray: np.ndarray, scale: float, screen_count: int) -> list[int]:
    """Find repeated isolated labels. A damaged alley cannot establish the pattern."""
    if scale < 8 or gray.shape[1] < 11 * scale or len(gray) < 6 * scale:
        return []
    paper = float(np.percentile(gray[::3, ::3], 90))
    if paper < 205:
        return []
    ink = gray < paper - 125
    rows = _label_rows(ink, scale)
    clear = []
    damaged = []
    for i in range(1, len(rows) - 1):
        top, bottom = rows[i]
        if not 1.35 * scale <= bottom - top <= 2.3 * scale:
            continue
        if top - rows[i - 1][1] < .7 * scale or rows[i + 1][0] - bottom < .3 * scale:
            continue
        row = ink[top:bottom]
        front = row[:, :round(2.4 * scale)]
        if (not front[:, :round(.9 * scale)].any() or not .08 <= front.mean() <= .55
                or front.any(axis=1).sum() < 1.25 * scale
                or row[:, round(2.5 * scale):round(5 * scale)].any(axis=0).sum() < scale
                or not _reference_block(row, scale)):
            continue
        alley = row[:, round(5 * scale):-round(3 * scale)]
        if any(b - a >= 2 * scale for a, b in _runs(~alley.any(axis=0))):
            clear.append(top)
        elif any(b - a >= 3 * scale for a, b in _runs(alley.any(axis=0))):
            # A broad smear between intact ends on an otherwise screened
            # page. Do not let ordinary tightly spaced text qualify as one.
            if any(b - a >= 2 * scale for line in alley for a, b in _runs(line)):
                damaged.append(top)

    if screen_count >= 3:
        return sorted(clear + damaged)
    return clear if len(clear) >= 3 else []
