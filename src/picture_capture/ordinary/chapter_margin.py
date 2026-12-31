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
    if not (x0 < head < body < x1 <= min(column.right, image.width)
            and 0 <= y0 < y1 <= min(layout.body_bottom, image.height)):
        return []
    # Leave space for stars or other small head prefixes outside the lane.
    edge = head - round(.21 * scale)
    with image.crop((x0, y0, x1, y1)) as region:
        ink = np.asarray(region.convert("L")) < 150
    if not _striped_margin(ink[:, :edge - x0], scale):
        return []
    inset = []
    for row in rows:
        start = row.y0 - rows[0].y0
        patch = ink[start:row.y1 - rows[0].y0, edge - x0:]
        xs = np.flatnonzero(patch.any(axis=0))
        if (xs.size >= scale and abs(edge + xs[0] - body) <= .18 * scale
                and patch.any(axis=1).sum() >= .45 * scale):
            inset.append(layout.body_top + row.y0)
    return inset


def suppress_chapter_margin(
    image: Image.Image, layout: DictionaryPageLayout, entries: list[Entry],
) -> tuple[list[Entry], list[dict[str, int | str]]]:
    """Veto only unconfirmed roles whose real text starts in the body lane."""
    scale = float(getattr(layout, "ordinary_line_height", 0) or 0)
    if (scale < 10 or getattr(layout, "indent_type", None) != "body"
            or layout.transform.kind != "identity" or not layout.columns):
        return entries, []
    inset = _inset_rows(image, layout, scale)
    if not inset:
        return entries, []
    kept = []
    events = []
    for entry in entries:
        if (entry.x == layout.columns[0].left
                and entry.ocr_source == "page_understanding:ordinary_layout_role"
                and not (entry.word or entry.manually_selected or entry.ocr_oversized_cjk
                         or entry.ocr_single_cjk)
                and any(abs(entry.y - y) <= .26 * scale for y in inset)):
            events.append({"column": 0, "y": int(entry.y), "reason": "striped_chapter_margin"})
        else:
            kept.append(entry)
    return kept, events
