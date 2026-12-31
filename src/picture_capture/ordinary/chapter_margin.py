"""Separate striped thumb indexes from the first column's printed indents."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..models import Entry
from .visual import _runs

if TYPE_CHECKING:
    from ..design.page_design import DictionaryPageLayout, LayoutLine


def _print_lanes(lines: list[LayoutLine], scale: float) -> tuple[int, int] | None:
    """Estimate nearby starts *without* the rows touching the thumb index."""
    heads = [r.first_x for r in lines if r.role == "entry"][:12]
    bodies = [r.first_x for r in lines if r.role == "body"][:12]
    if len(heads) < 3 or len(bodies) < 5:
        return None
    head, body = round(float(np.median(heads))), round(float(np.median(bodies)))
    if not .46 * scale <= body - head <= 1.3 * scale:
        return None
    for offsets, center in ((heads, head), (bodies, body)):
        if sum(abs(x - center) <= .2 * scale for x in offsets) < .6 * len(offsets):
            return None
    return head, body


def _striped_margin(ink: np.ndarray, scale: float) -> bool:
    """Require many thin, evenly spaced rules, isolated from the head lane."""
    gap = round(.32 * scale)
    if ink.shape[1] < 2 * scale:
        return False
    # Small prefixes can sit between the index and the text. Look for
    # a continuous gap before them, not necessarily against the text.
    gaps = [a for a, b in _runs(~ink.any(axis=0))
            if b - a >= gap and b >= ink.shape[1] - .7 * scale]
    if not gaps or gaps[-1] < 1.5 * scale:
        return False
    field = ink[:, :gaps[-1]]
    bands = [(a, b) for a, b in _runs(field.mean(axis=1) >= .55)
             if b - a <= .18 * scale]
    if len(bands) < 6 or bands[-1][1] - bands[0][0] < .75 * len(ink):
        return False
    pitch = np.diff([a for a, _ in bands])
    typical = np.median(pitch)
    return bool(.13 * scale <= typical <= .42 * scale
                and np.mean(abs(pitch - typical) <= .08 * scale) >= .75)


def _inset_rows(image: Image.Image, layout: DictionaryPageLayout, scale: float) -> list[int]:
    column = layout.columns[0]
    rows = []
    for row in column.lines[:6]:
        if (row.role != "entry" or row.first_x > -.85 * scale
                or not .5 * scale <= row.y1 - row.y0 <= 1.5 * scale
                or (rows and not 0 <= row.y0 - rows[-1].y1 <= .6 * scale)):
            break
        rows.append(row)
    if len(rows) < 2 or rows[0].y0 > scale:
        return []
    lanes = _print_lanes(column.lines[len(rows):], scale)
    if lanes is None:
        return []
    head, body = (column.left + offset for offset in lanes)
    x0, x1 = max(0, head - round(4 * scale)), body + round(3 * scale)
    y0, y1 = layout.body_top + rows[0].y0, layout.body_top + rows[-1].y1
    if not (x0 + 2 * scale <= head < body < x1 <= min(column.right, image.width)
            and 0 <= y0 < y1 <= min(layout.body_bottom, image.height)):
        return []
    # Leave space for stars or other small head prefixes outside the lane.
    edge = head - round(.21 * scale)
    with image.crop((x0, y0, x1, y1)) as region:
        ink = np.asarray(region.convert("L")) < 150
    if not _striped_margin(ink[:, :edge - x0], scale):
        return []
    inset = []
    for i, row in enumerate(rows):
        start = row.y0 - rows[0].y0
        patch = ink[start:row.y1 - rows[0].y0, edge - x0:]
        # Resampling can leave the bottom of a star from the previous
        # row just inside the search window. Ignore only the outside part
        # sharing its X position with substantial ink above the seam.
        fringe = patch[:, :head - edge]
        fy, fx = np.nonzero(fringe)
        if i and fx.size and fy.max() < .16 * scale:
            above = ink[max(0, start - round(.7 * scale)):start, edge - x0:head - x0]
            if above[:, fx].any(axis=1).sum() >= .2 * scale:
                patch = patch.copy()
                patch[:, :head - edge] = False
        xs = np.flatnonzero(patch.any(axis=0))
        if (xs.size >= scale and abs(edge + xs[0] - body) <= .18 * scale
                and patch.any(axis=1).sum() >= .45 * scale):
            inset.append(layout.body_top + row.y0)
    return inset


def _centered_specimen(
    image: Image.Image, layout: DictionaryPageLayout, scale: float,
) -> int | None:
    """A row of enlarged type samples straddles the gutter above both columns."""
    if len(layout.columns) != 2:
        return None
    left, right = layout.columns
    if not left.lines or len(right.lines) < 3:
        return None
    first, second, following = right.lines[:3]
    if (first.role != "entry" or first.first_x >= 0 or second.role != "body"
            or second.y0 != first.y1 or first.y0 > 4 * scale
            or not 1.8 * scale <= second.y1 - first.y0 <= 3 * scale
            or min(left.lines[0].y0, following.y0) - second.y1 < 2 * scale
            or abs(left.lines[0].y0 - following.y0) > .5 * scale):
        return None
    x0, x1 = left.left, right.right
    y = layout.body_top + first.y0
    y0 = y - round(scale)
    y1 = layout.body_top + following.y0 + round(scale)
    if not (0 <= x0 < left.right < right.left < x1 <= image.width
            and 0 <= y0 < y1 <= min(image.height, layout.body_bottom)):
        return None
    with image.crop((x0, y0, x1, y1)) as region:
        ink = np.asarray(region.convert("L")) < 150
    bottom = layout.body_top + second.y1 - y0
    if ink[:round(.7 * scale)].any() or ink[bottom + 1:bottom + round(1.8 * scale)].any():
        return None
    # Check a common baseline and a variety of heights, with real glyphs
    # crossing the gutter. Independent column titles leave the gutter blank.
    glyphs = _runs(ink[:bottom].any(axis=0))
    if not 4 <= len(glyphs) <= 12:
        return None
    a, b = glyphs[0][0], glyphs[-1][1]
    center = (left.right + right.left) / 2 - x0
    if (abs((a + b) / 2 - center) > scale or b - a > .55 * (x1 - x0)
            or not any(x0 + l < left.right < x0 + r for l, r in glyphs)
            or not any(x0 + l < right.left < x0 + r for l, r in glyphs)):
        return None
    heights = []
    for l, r in glyphs:
        ys = np.flatnonzero(ink[:bottom, l:r].any(axis=1))
        if r - l < .6 * scale or bottom - ys[-1] > .3 * scale:
            return None
        heights.append(ys[-1] - ys[0] + 1)
    if min(heights) < scale or max(heights) - min(heights) < .5 * scale:
        return None
    for col in (left, right):
        if ink[-round(scale):, col.left - x0:col.right - x0].any(axis=0).sum() < 3 * scale:
            return None
    return y


def suppress_chapter_margin(
    image: Image.Image, layout: DictionaryPageLayout, entries: list[Entry],
) -> tuple[list[Entry], list[dict[str, int | str]]]:
    """Veto only unconfirmed roles supported by chapter artwork."""
    scale = float(getattr(layout, "ordinary_line_height", 0) or 0)
    if (scale < 10 or getattr(layout, "indent_type", None) != "body"
            or layout.transform.kind != "identity" or not layout.columns):
        return entries, []
    inset = _inset_rows(image, layout, scale)
    title = _centered_specimen(image, layout, scale)
    if not inset and title is None:
        return entries, []
    kept = []
    events = []
    for entry in entries:
        inside = (entry.x == layout.columns[0].left
                  and any(abs(entry.y - y) <= .26 * scale for y in inset))
        specimen = (title is not None and entry.x == layout.columns[1].left
                    and abs(entry.y - title) <= .26 * scale)
        if ((inside or specimen) and entry.ocr_source == "page_understanding:ordinary_layout_role"
                and not (entry.word or entry.manually_selected or entry.ocr_oversized_cjk
                         or entry.ocr_single_cjk)):
            reason = "centered_specimen" if specimen else "striped_chapter_margin"
            events.append({"column": int(specimen), "y": int(entry.y), "reason": reason})
        else:
            kept.append(entry)
    return kept, events
