"""Recover a repeated printed start mistaken for a detachable prefix."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..proofreading.classification import get_entry_classification

if TYPE_CHECKING:
    from ..design.page_design import ColumnDesign, LayoutLine
    from ..models import Entry


def _sample(
    image: Image.Image, left: int, row: LayoutLine, top: int, scale: float, *, check_tip: bool = False,
) -> np.ndarray | None:
    """Include enough ink beyond the first glyph to exclude a lone bullet."""
    x, y = left + row.first_x, top + row.y0
    right, bottom = x + round(1.5 * scale), top + row.y1
    pad = 2 if check_tip else 1
    if x < 0 or y < pad or right > image.width or bottom > image.height:
        return None
    with image.crop((x, y - pad, right, bottom)) as patch:
        gray = np.asarray(patch.convert("L"))
    ink = gray[pad:] < 145
    above = gray[:pad] < 145
    if above.any():
        # A single pixel adjoining an ascender may lie just outside the
        # row. Require full separation above it and matching ink below.
        if (not check_tip or above.sum() != 1 or not (above[-1] & ink[0]).any()):
            return None
    if (not .23 <= ink.mean() <= .60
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


def _outer_word(row: LayoutLine, head: float, scale: float) -> bool:
    """A broad joined word or a detached initial in the outer lane."""
    if (row.role != "body" or row.anchor_x is None or abs(row.first_x - head) > .28 * scale
            or not .65 * scale <= row.anchor_height <= 1.15 * scale):
        return False
    offset = row.anchor_x - row.first_x
    if row.has_small_prefix:
        return .4 * scale <= offset <= .85 * scale
    return abs(offset) <= .1 * scale and row.anchor_width >= 1.8 * scale


def repeated_outer_words(
    image: Image.Image, col: ColumnDesign, top: int, scale: float, local: list[Entry],
) -> list[int]:
    """Recover one or two consecutive outer words bracketed by real entries.

    Projected anchor positions drift with page skew. Use the preceding
    printed edge for local alignment, but insist on additional independent
    evidence from the same column. Never bootstrap from a recovered row.
    """
    if len(local) < 10 or col.body_mode.support < 12:
        return []
    modes = [m for m in col.entry_modes if m.support >= 5]
    body = col.body_mode.center
    if len(modes) != 1 or not .75 * scale <= body - modes[0].center <= 1.35 * scale:
        return []
    head = modes[0].center
    confirmed = _confirmed_starts(local)
    lines = col.lines
    tolerance = round(.22 * scale)
    found = []

    def witness(r: LayoutLine) -> bool:
        return r.role == "entry" and any(abs(top + r.y0 - y) <= .26 * scale for y in confirmed)

    def sample(r: LayoutLine) -> np.ndarray | None:
        return _sample(image, col.left, r, top, scale, check_tip=True)

    for i in range(1, len(lines) - 1):
        row = lines[i]
        if not _outer_word(row, head, scale) or not witness(lines[i - 1]):
            continue
        end = i + 1
        if _outer_word(lines[end], head, scale):
            end += 1
        # Allow one actual inset continuation before the next known entry.
        stop = end
        if stop < len(lines) and lines[stop].role == "body":
            if not .85 * scale <= lines[stop].first_x - row.first_x <= 1.35 * scale:
                continue
            stop += 1
        if stop >= len(lines) or not witness(lines[stop]):
            continue
        run = lines[i - 1:stop + 1]
        if (any(not .75 * scale <= r.y1 - r.y0 <= 1.3 * scale for r in run)
                or any(not 0 < b.y0 - a.y1 <= .45 * scale for a, b in zip(run, run[1:]))
                or any(abs(top + r.y0 - e.y) <= .7 * scale for r in run[1:-1] for e in local)
                or any(abs(r.first_x - row.first_x) > .16 * scale for r in (*lines[i - 1:end], lines[stop]))):
            continue
        candidate = sample(row)
        if candidate is None:
            continue

        def matches(r: LayoutLine) -> bool:
            mask = sample(r)
            return mask is not None and _same_print(candidate, mask, tolerance)

        if not matches(lines[i - 1]) or (end > i + 1 and not matches(lines[i + 1])):
            continue
        if stop == end and not matches(lines[stop]):
            continue
        votes = 0
        for peer in lines[max(0, i - 6):i + 7]:
            if abs(peer.first_x - row.first_x) <= .2 * scale and witness(peer) and matches(peer):
                votes += 1
                if votes == 3:
                    found.extend(top + r.y0 - 1 for r in lines[i:end])
                    break
    return found
