"""Inspect body-indent runs in upright source pixels, without reading the text."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..illustration.detection import _rle_components

if TYPE_CHECKING:
    from ..design.page_design import ColumnDesign, LayoutLine


def _weak_margin(ink: np.ndarray, start: int, head: int, scale: float) -> bool:
    """Distinguish sparse dirt in an empty indent from printed punctuation."""
    text = ink[:, start:]
    if (not text[:, :round(.1 * scale)].any() or text.any(axis=0).sum() < 1.5 * scale
            or text.any(axis=1).sum() < .65 * scale):
        return False
    # Leave a narrow allowance for the ragged left edge of the body glyph.
    lane = ink[:, :start - round(.08 * scale)]
    if not 0 < lane.sum() <= .014 * scale**2:
        return False
    parts = list(_rle_components(lane))
    left = min(x for x, *_ in parts)
    if left <= head + .2 * scale:
        # At the head alignment even a single small dot could be meaningful.
        # Require separated fragments, none with a substantial stroke.
        return (len(parts) >= 2 and abs(left - head) <= .2 * scale
                and all(max(r - x, b - y) <= .15 * scale and area <= .004 * scale**2
                        for x, y, r, b, area in parts))
    # Between alignments only a low, narrow stray mark is admissible.
    # Protect round dots, horizontal dashes and complete prefix glyphs.
    if left < head + .28 * scale or start - left < .25 * scale:
        return False
    x, y, r, b, area = max(parts, key=lambda p: p[-1])
    return (all(t >= .55 * len(ink) and end - t <= .2 * scale and right - first <= .16 * scale
                for first, t, right, end, _ in parts)
            and b - y > r - x and area < .62 * (r - x) * (b - y))


def _aligned(row: LayoutLine, x: float, scale: float) -> bool:
    return (abs(row.first_x - x) <= .16 * scale
            and .7 * scale <= row.y1 - row.y0 <= 1.3 * scale)


def continuation_noise(
    image: Image.Image, column: ColumnDesign, top: int, scale: float, existing: list[int],
) -> list[int]:
    """An inner continuation below another inner row can acquire a false outer start."""
    body = column.body_mode.center
    heads = [m for m in column.entry_modes if m.support >= 5
             and .5 * scale <= body - m.center <= 1.15 * scale]
    if scale < 28 or len(heads) != 1:
        return []
    head = heads[0].center
    vetoes = []
    for prev, row, after in zip(column.lines, column.lines[1:], column.lines[2:]):
        if (prev.role != "body" or row.role != "entry" or after.role not in ("body", "entry")
                or not _aligned(prev, body, scale)
                or not _aligned(after, body if after.role == "body" else head, scale)
                or row.anchor_x is None or abs(row.anchor_x - body) > .16 * scale
                or not .7 * scale <= row.anchor_height <= 1.2 * scale
                or not .75 * scale <= row.y1 - row.y0 <= 1.3 * scale
                or not head - .2 * scale <= row.first_x <= row.anchor_x - .25 * scale
                or not 0 <= row.y0 - prev.y1 <= .45 * scale
                or not 0 <= after.y0 - row.y1 <= .45 * scale):
            continue
        if any((r.role == "entry") != any(abs(top + r.y0 - y) <= .26 * scale for y in existing)
               for r in (prev, row, after)):
            continue
        x0 = column.left + round(head - .28 * scale)
        anchor = column.left + row.anchor_x
        x1 = anchor + round(3 * scale)
        y0, y1 = top + row.y0, top + row.y1
        if not (0 <= x0 < anchor < x1 <= min(image.width, column.right)
                and 0 <= y0 < y1 <= image.height):
            continue
        with image.crop((x0, y0, x1, y1)) as region:
            ink = np.asarray(region.convert("L")) < 160
        if _weak_margin(ink, anchor - x0, column.left + round(head) - x0, scale):
            vetoes.append(y0)
    return vetoes
