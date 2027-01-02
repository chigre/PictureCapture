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


def _confirmed_starts(local: list[Entry]) -> list[int]:
    return [
        e.y for e in local
        if e.ocr_source == "page_understanding:ordinary_layout_role"
        and not (e.word or e.manually_selected or e.ocr_single_cjk or e.ocr_oversized_cjk)
        and not get_entry_classification(e).manual_override
    ]


def wrapped_initials(
    image: Image.Image, col: ColumnDesign, top: int, scale: float, local: list[Entry],
) -> list[int]:
    """Verify a repeated prefix followed by an inset line in a sloping column.

    A joined initial can push the anchor into the body lane. Compare the
    physical start with three nearby printed heads, including one beyond
    the continuation. Never use another recovered start as a witness.
    """
    modes = [m for m in col.entry_modes if m.support >= 5]
    if len(modes) != 1 or len(local) < 5:
        return []
    head, body = modes[0].center, col.body_mode.center
    if not .75 * scale <= body - head <= 1.35 * scale:
        return []
    confirmed = _confirmed_starts(local)
    found = []
    for i in range(2, len(col.lines) - 2):
        row = col.lines[i]
        if (row.role != "body" or not row.has_small_prefix or row.anchor_x is None
                or row.anchor_x < body or row.anchor_x - row.first_x < 1.35 * scale
                or abs(row.first_x - head) > .28 * scale):
            continue
        run = col.lines[i - 2:i + 3]
        before, prev, _, inset, after = run
        if (inset.role != "body" or abs(inset.first_x - body) > .22 * scale
                or not .85 * scale <= inset.first_x - row.first_x <= 1.35 * scale
                or any(not .75 * scale <= r.y1 - r.y0 <= 1.3 * scale for r in run)
                or any(not 0 < b.y0 - a.y1 <= .45 * scale for a, b in zip(run, run[1:]))
                or any(abs(top + r.y0 - e.y) <= .7 * scale for r in (row, inset) for e in local)):
            continue
        peers = (before, prev, after)
        if any(r.role != "entry" or abs(r.first_x - row.first_x) > .12 * scale
               or not any(abs(top + r.y0 - y) <= .26 * scale for y in confirmed) for r in peers):
            continue
        mask = _sample(image, col.left, row, top, scale)
        if mask is not None and all(
            (other := _sample(image, col.left, r, top, scale)) is not None
            and _same_print(mask, other, round(.22 * scale)) for r in peers
        ):
            found.append(top + row.y0 - 1)
    return found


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
    confirmed = _confirmed_starts(local)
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
