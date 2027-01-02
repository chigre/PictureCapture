"""Column-local evidence for display rows with a small outer reference block."""
from __future__ import annotations

from typing import NamedTuple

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


def _reference_block(row: np.ndarray, scale: float, *, allow_inset: bool = False) -> bool:
    # Several small separated shapes near the outer edge, vertically inset
    # from the display type. A single blob or a full-height rule cannot vote.
    right = row[:, -round(3 * scale):]
    ys = np.flatnonzero(right.sum(axis=1) >= max(2, round(.12 * scale)))
    xs = right.sum(axis=0) >= 2
    groups = _runs(xs)
    edge = round(.8 * scale)
    if allow_inset and len(groups) >= 4 and all(
        right[:, x:b].any(axis=1).sum() >= .4 * scale for x, b in groups
    ):
        edge = int(np.ceil(.8 * scale)) + 1
    return bool(
        ys.size and ys[0] >= .17 * len(row) and ys[-1] < .95 * len(row)
        and .5 * scale <= ys[-1] - ys[0] + 1 <= 1.05 * scale
        and xs.sum() >= .8 * scale and xs[-edge:].any()
        and len(groups) >= 2
    )


def _stained_reference(gray: np.ndarray, scale: float) -> bool:
    """A dark reference number beneath a stain on textured display type.

    Require three separated groups with a common vertical band. Ignore
    isolated specks above the numbers but never a second strong line.
    """
    right = gray[:, -round(3 * scale):] < 85
    runs = _runs(right.sum(axis=1) >= round(.26 * scale))
    if len(runs) != 1:
        return False
    t, b = runs[0]
    if not (.55 * scale <= b - t <= scale and t >= .22 * len(gray) and b <= .93 * len(gray)):
        return False
    core = right[t:b]
    xs = core.sum(axis=0) >= 2
    groups = _runs(xs)
    if (not xs[-round(.75 * scale):].any() or xs.sum() < .9 * scale
            or sum(core[:, x:r].any(axis=1).sum() >= .45 * scale for x, r in groups) < 3):
        return False
    # Halftone print or a broad correction smear, never just a short
    # label with white space between it and a small marginal note.
    midtones = (gray > 155) & (gray < 238)
    tiles = [block.mean() for block in np.array_split(midtones, 8, axis=1)]
    return min(tiles) >= .04 and sum(value >= .18 for value in tiles) >= 4


class NumberedBands(NamedTuple):
    clear: list[int]
    damaged: list[int]
    inset: list[int]
    stained: list[int]

    def supported(self, screen_count: int) -> list[int]:
        eligible = self.clear + self.inset if len(self.clear) >= 3 or screen_count >= 3 else []
        if screen_count >= 3:
            eligible.extend(self.damaged)
        if screen_count:
            eligible.extend(self.stained)
        return sorted(set(eligible))


def numbered_heading_bands(gray: np.ndarray, scale: float) -> NumberedBands:
    """Find repeated isolated labels. A damaged alley cannot establish the pattern."""
    if scale < 8 or gray.shape[1] < 11 * scale or len(gray) < 6 * scale:
        return NumberedBands([], [], [], [])
    paper = float(np.percentile(gray[::3, ::3], 90))
    if paper < 205:
        return NumberedBands([], [], [], [])
    ink = gray < paper - 125
    rows = _label_rows(ink, scale)
    clear = []
    damaged = []
    inset = []
    stained = []
    for i in range(1, len(rows) - 1):
        top, bottom = rows[i]
        following = rows[i + 1]
        # A detached final stroke may be separated by one more blank
        # pixel than the usual within-glyph gap. Only join a single
        # scanline below tall type, with whitespace after the fragment.
        next_top = following[0]
        if (i + 2 < len(rows) and bottom - top >= 1.2 * scale
                and following[1] - next_top == 1 and next_top - bottom <= .2 * scale
                and rows[i + 2][0] - following[1] >= .5 * scale):
            bottom = following[1]
            next_top = rows[i + 2][0]
        if not 1.35 * scale <= bottom - top <= 2.3 * scale:
            continue
        if top - rows[i - 1][1] < .7 * scale or next_top - bottom < .3 * scale:
            continue
        row = ink[top:bottom]
        front = row[:, :round(2.4 * scale)]
        if (not front[:, :round(.9 * scale)].any() or not .08 <= front.mean() <= .55
                or front.any(axis=1).sum() < 1.25 * scale
                or row[:, round(2.5 * scale):round(5 * scale)].any(axis=0).sum() < scale):
            continue
        if (1.55 * scale <= bottom - top <= 2.1 * scale
                and top - rows[i - 1][1] >= scale and next_top - bottom >= .5 * scale
                and _stained_reference(gray[top:bottom], scale)):
            stained.append(top)
        # Inset digits need four substantial strokes and a proven pattern.
        regular = _reference_block(row, scale)
        if not regular and not _reference_block(row, scale, allow_inset=True):
            continue
        alley = row[:, round(5 * scale):-round(3 * scale)]
        if any(b - a >= 2 * scale for a, b in _runs(~alley.any(axis=0))):
            (clear if regular else inset).append(top)
        elif regular and any(b - a >= 3 * scale for a, b in _runs(alley.any(axis=0))):
            # A broad smear between intact ends on an otherwise screened
            # page. Do not let ordinary tightly spaced text qualify as one.
            if any(b - a >= 2 * scale for line in alley for a, b in _runs(line)):
                damaged.append(top)

    return NumberedBands(clear, damaged, inset, stained)


def numbered_heading_rows(gray: np.ndarray, scale: float, screen_count: int) -> list[int]:
    return numbered_heading_bands(gray, scale).supported(screen_count)
