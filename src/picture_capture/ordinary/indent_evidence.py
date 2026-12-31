"""Check consecutive Latin headwords against their printed indentation."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..illustration.detection import _rle_components
from ..models import Entry

if TYPE_CHECKING:
    from ..design.page_design import ColumnDesign, DictionaryPageLayout, LayoutLine


def _bold_front(image: Image.Image, x: int, y: int, height: int, scale: float) -> bool:
    """Look for sustained heavy print, excluding thin hanging punctuation."""
    width = round(3 * scale)
    if x < 0 or x + width > image.width or y < 1 or y + height > image.height:
        return False
    with image.crop((x, y - 1, x + width, y + height)) as patch:
        ink = np.asarray(patch.convert("L")) < 145
    if ink[0].any() or ink[1:].mean() < .20:
        return False
    # Require thick strokes in several places across the leading word.
    step = max(1, round(.045 * scale))
    core = (ink[step:-step, step:-step] & ink[:-2 * step, step:-step]
            & ink[2 * step:, step:-step] & ink[step:-step, :-2 * step]
            & ink[step:-step, 2 * step:])
    return all(part.mean() >= .035 for part in np.array_split(core, 3, axis=1))


def _missing_starts(
    image: Image.Image, column: ColumnDesign, top: int, scale: float, existing: list[int],
) -> list[int]:
    """An outer row wrongly merged with a short, inner continuation."""
    modes = [m for m in getattr(column, "entry_modes", ()) if m.support >= 5]
    if len(modes) != 1:
        return []
    head, body = modes[0].center, column.body_mode.center
    if not .46 * scale <= body - head <= 1.2 * scale:
        return []
    found = []
    for i in range(1, len(column.lines) - 2):
        prev, row, follow, after = column.lines[i - 1:i + 3]
        if (prev.role != "entry" or row.role != "body" or follow.role != "body"
                or after.role != "entry" or row.has_small_prefix
                or abs(row.first_x - head) > .15 * scale
                or abs(row.first_x - prev.first_x) > .15 * scale
                or abs(follow.first_x - body) > .18 * scale
                or not .45 * scale <= row.anchor_height <= .8 * scale
                or abs(after.first_x - head) > .2 * scale
                or not .8 * scale <= row.y1 - row.y0 <= 1.3 * scale
                or not 0 < row.y0 - prev.y1 < .45 * scale
                or not 0 <= follow.y0 - row.y1 < .45 * scale):
            continue
        y = top + row.y0
        if (any(abs(y - v) <= .7 * scale for v in existing)
                or not all(any(abs(top + r.y0 - v) <= .26 * scale for v in existing)
                           for r in (prev, after))):
            continue
        if _bold_front(image, column.left + row.first_x, y, row.y1 - row.y0, scale):
            found.append(y - 1)
    return found


def _prefix_spill(
    image: Image.Image, left: int, top: int, body: float, scale: float,
    upper: LayoutLine, lower: LayoutLine,
) -> int | None:
    """A stack of small aligned marks extends just into an adjacent body row."""
    start = min(upper.first_x, lower.first_x)
    if (not .85 * scale <= body - start <= 1.65 * scale
            or abs(upper.first_x - lower.first_x) > .22 * scale
            or not 0 <= lower.y0 - upper.y1 <= .4 * scale):
        return None
    x0 = left + start - round(.18 * scale)
    x1 = left + round(body + 2 * scale)
    pad = round(.68 * scale)
    y0, y1 = top + upper.y0 - pad, top + lower.y1 + pad
    if x0 < 0 or x1 > image.width or y0 < 0 or y1 > image.height:
        return None
    with image.crop((x0, y0, x1, y1)) as region:
        ink = np.asarray(region.convert("L")) < 150
    marks = sorted((t, b, x, r) for x, t, r, b, size in _rle_components(ink[:, :round(scale)])
                   if .04 * scale <= x <= .3 * scale and .25 * scale <= r - x <= .55 * scale
                   and .27 * scale <= b - t <= .58 * scale and size >= .045 * scale**2)
    if not 2 <= len(marks) <= 3:
        return None
    if any(not .42 * scale <= b[0] - a[0] <= .85 * scale
           or abs(a[2] - b[2]) > .11 * scale for a, b in zip(marks, marks[1:])):
        return None
    edge = max(r for _, _, _, r in marks)
    for row, other in ((upper, lower), (lower, upper)):
        a, b = top + row.y0 - y0, top + row.y1 - y0
        c, d = top + other.y0 - y0, top + other.y1 - y0
        middle = (marks[0][0] + marks[-1][1]) / 2
        if (not c <= middle < d or marks[0][0] > b or marks[-1][1] < a
                or not .5 * scale <= b - a <= 1.5 * scale):
            continue
        # Only a small tail at the shared seam can belong to this stack.
        tail = np.flatnonzero(ink[a:b, :edge].any(axis=1))
        if not tail.size or (b - a - tail[0] if row is upper else tail[-1] + 1) > .3 * scale:
            continue
        inset = np.flatnonzero(ink[a:b, edge:].any(axis=0))
        front = np.flatnonzero(ink[c:d, edge:].any(axis=0))
        if (inset.size >= .65 * scale and front.size >= .65 * scale
                and abs(x0 + edge + inset[0] - left - body) <= .2 * scale
                and .38 * scale <= inset[0] - front[0] <= .95 * scale):
            return top + row.y0
    return None


def reconcile_indent_entries(
    image: Image.Image, layout: DictionaryPageLayout, entries: list[Entry],
) -> list[Entry]:
    """Apply before the common page/section filter. Preserve all confirmed rows."""
    scale = float(getattr(layout, "ordinary_line_height", 0) or 0)
    if (getattr(layout, "indent_type", None) != "body" or scale < 14
            or layout.transform.kind != "identity"):
        return entries
    top = layout.body_top
    added = []
    rejected = set()
    for col in layout.columns:
        body = getattr(col, "body_mode", None)
        if body is None or body.support < 6 or col.right - col.left < 7 * scale:
            continue
        local = [e for e in entries if e.x == col.left]
        missing = _missing_starts(image, col, top, scale, [e.y for e in local])
        for y in missing:
            added.append(Entry("", col.left, y, ocr_source="ordinary_bold_indent",
                               issue_type="ORDINARY_BOLD_INDENT"))
        for upper, lower in zip(col.lines, col.lines[1:]):
            if upper.role != "entry" or lower.role != "entry":
                continue
            y = _prefix_spill(image, col.left, top, body.center, scale, upper, lower)
            if y is None or not all(any(abs(e.y - top - r.y0) <= .26 * scale for e in local)
                                    for r in (upper, lower)):
                continue
            for entry in local:
                if (abs(entry.y - y) <= .26 * scale
                        and entry.ocr_source == "page_understanding:ordinary_layout_role"
                        and not (entry.word or entry.manually_selected or entry.ocr_single_cjk
                                 or entry.ocr_oversized_cjk)):
                    rejected.add(id(entry))
    if not added and not rejected:
        return entries
    return [e for e in entries if id(e) not in rejected] + added
