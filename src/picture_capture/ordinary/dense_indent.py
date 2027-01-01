"""Recover a repeated printed start mistaken for a detachable prefix."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..proofreading.classification import get_entry_classification

if TYPE_CHECKING:
    from ..design.page_design import ColumnDesign, LayoutLine
    from ..models import Entry


def _sample(image: Image.Image, left: int, row: LayoutLine, top: int, scale: float) -> np.ndarray | None:
    """Include enough ink beyond the first glyph to exclude a lone bullet."""
    x, y = left + row.first_x, top + row.y0
    right, bottom = x + round(1.5 * scale), top + row.y1
    if x < 0 or y < 1 or right > image.width or bottom > image.height:
        return None
    with image.crop((x, y - 1, right, bottom)) as patch:
        gray = np.asarray(patch.convert("L"))
    ink = gray[1:] < 145
    if ((gray[0] < 145).any() or not .23 <= ink.mean() <= .60
            or ink.any(axis=0).sum() < scale):
        return None
    return ink


def _same_print(a: np.ndarray, b: np.ndarray, tolerance: int) -> bool:
    """Require heavy overlap even counting ink outside the shared height."""
    required = .85 * (a.sum() + b.sum()) / 2
    for shift in range(-tolerance, tolerance + 1):
        first, second = max(0, shift), max(0, -shift)
        size = min(len(a) - first, len(b) - second)
        if np.count_nonzero(a[first:first + size] & b[second:second + size]) >= required:
            return True
    return False


def dense_starts(
    image: Image.Image, col: ColumnDesign, top: int, scale: float, local: list[Entry],
) -> list[int]:
    """Check physical starts when inferred body anchors drift inside words.

    Dense sequences with common initials can lose nearly all their roles.
    Require both an independent inset continuation lane and a dominant
    outer lane with multiple automatic examples of the same printed start.
    Inferred rows never become witnesses for other rows.
    """
    lines = col.lines
    if len(lines) < 24 or not 5 <= len(local) <= .35 * len(lines):
        return []
    confirmed = [e.y for e in local if e.ocr_source == "page_understanding:ordinary_layout_role"
                 and not (e.word or e.manually_selected or e.ocr_single_cjk or e.ocr_oversized_cjk)
                 and not get_entry_classification(e).manual_override]
    anchors = [r for r in lines if r.role == "entry"
               and any(abs(top + r.y0 - y) <= .26 * scale for y in confirmed)]
    if len(anchors) < 5:
        return []
    head = float(np.median([r.first_x for r in anchors]))
    if abs(head) > .45 * scale or col.body_mode.center - head < 1.4 * scale:
        return []
    aligned = [r for r in lines if abs(r.first_x - head) <= .15 * scale
               and .8 * scale <= r.y1 - r.y0 <= 1.25 * scale]
    if (len(aligned) < .6 * len(lines)
            or sum(r.has_small_prefix for r in aligned) < .6 * len(aligned)
            or sum(r.role == "body" and .65 * scale <= r.first_x - head <= 1.4 * scale
                   for r in lines) < 5):
        return []
    samples = []
    pending = []
    for row in aligned:
        y = top + row.y0
        if row.role == "entry" and any(abs(y - v) <= .26 * scale for v in confirmed):
            mask = _sample(image, col.left, row, top, scale)
            if mask is not None:
                samples.append(mask)
        elif row.role == "body" and not any(abs(y - e.y) <= .7 * scale for e in local):
            pending.append(row)
    if len(samples) < 5:
        return []
    found = []
    for row in pending:
        candidate = _sample(image, col.left, row, top, scale)
        if candidate is None:
            continue
        votes = 0
        for mask in samples:
            if _same_print(candidate, mask, round(.22 * scale)):
                votes += 1
                if votes == 3:
                    found.append(top + row.y0 - 1)
                    break
    return found
