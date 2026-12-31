"""Check for marginal marks mistaken for row starts on indented CJK pages."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..layout.page_understanding import uses_cjk_role_model
from ..models import AppSettings, Entry
from .final_visual_consistency import _column_of

if TYPE_CHECKING:
    from ..design.page_design import ColumnDesign, DictionaryPageLayout, LayoutLine


def _terminal_stroke(
    gray: np.ndarray, column: ColumnDesign, y: int, scale: int,
) -> bool:
    """An isolated pen stroke descends out of the print column into the margin."""
    left, right = column.left, column.right
    if left < scale or y < scale or y + 2 * scale > gray.shape[0]:
        return False
    # Keep even a one-character footer if there is surrounding print, or
    # if the stroke does not run well beyond the detected row.
    if np.any(gray[y - scale:y + 2 * scale, left + scale:right] < 170):
        return False
    ink = gray[y:y + 2 * scale, left - scale:left + scale] < 170
    rows, xs = np.nonzero(ink)
    if np.count_nonzero(ink.any(axis=1)) < 1.8 * scale:
        return False
    start = xs[rows < scale * .45]
    end = xs[rows >= scale * 1.55]
    return bool(
        start.size and end.size and np.median(start) > scale * 1.4
        and np.median(end) < scale * .8
        and np.max(ink.sum(axis=1)) < .7 * scale
    )


def _inset_reason(
    patch: np.ndarray, lines: list[LayoutLine], i: int, prior: Entry,
    top: int, scale: int, indent: float,
) -> str | None:
    """Compare local anchors, since the column's mode centers include drift."""
    line = lines[i]
    if prior.ocr_source == "ordinary_bracket_pair":
        j = i - 1
        if j and lines[j].role == "body":
            j -= 1
        head = lines[j]
        if (abs(top + head.y0 - prior.y) > .35 * scale or head.anchor_x is None
                or line.anchor_x is None or line.first_x >= 0 or head.anchor_x < 0):
            return None
        # A rule or fleck lies outside the column. The entire printed
        # head lane must be empty and the next word must start in the body.
        first = line.anchor_x
        if abs(first - head.anchor_x - indent) > .24 * scale:
            return None
        if j < i - 1:
            body = lines[i - 1]
            if body.anchor_x is None or abs(first - body.anchor_x) > .2 * scale:
                return None
        lane = patch[:, :first - round(.12 * scale)]
        if lane.shape[1] < .55 * scale or np.any(lane < 170):
            return None
        reason = "outside_mark"
    elif prior.ocr_oversized_cjk and i + 1 < len(lines):
        j = i - 1
        head = lines[j]
        body = lines[i + 1]
        if (abs(top + head.y0 - prior.y) > .35 * scale or head.anchor_x is None
                or head.anchor_height < 1.55 * scale or body.role != "body"
                or body.anchor_x is None or not 0 < body.y0 - line.y0 <= 1.6 * scale
                or abs(body.anchor_x - head.anchor_x - indent) > .24 * scale
                or not 0 < line.anchor_width < .3 * scale):
            return None
        # Pencil crossing the large head's baseline. Require a pale mark
        # followed by dark type aligned with the following continuation.
        active = np.flatnonzero((patch < 120).sum(axis=0) >= .12 * scale)
        if not active.size or abs(int(active[0]) - body.anchor_x) > .2 * scale:
            return None
        first = int(active[0])
        lane = patch[:, :first - round(.12 * scale)]
        if (lane.shape[1] < .55 * scale or np.any(lane < 135)
                or (lane < 175).sum() < .05 * scale ** 2):
            return None
        reason = "pale_mark"
    else:
        return None
    if not all(-.2 * scale <= lines[k].y0 - lines[k - 1].y1 <= .65 * scale
               for k in range(j + 1, i + 1)):
        return None
    ink = patch[:, first:] < 135
    if ink.any(axis=0).sum() < 3 * scale or ink.any(axis=1).sum() < .5 * scale:
        return None
    return reason


def suppress_margin_artifacts(
    image: Image.Image, settings: AppSettings, layout: DictionaryPageLayout, entries: list[Entry],
) -> tuple[list[Entry], list[dict[str, int | str]]]:
    """Only veto unconfirmed Layout roles in a well-supported bracket column."""
    columns = list(layout.columns)
    if (len(columns) < 2 or not uses_cjk_role_model(settings)
            or getattr(layout, "indent_type", "") != "body"
            or layout.transform.kind != "identity"):
        return list(entries), []
    scale = round(getattr(layout, "ordinary_line_height", 0))
    top = int(getattr(layout, "body_top", 0))
    gray = None
    rejected = set()
    events = []
    for index, column in enumerate(columns):
        members = sorted((e for e in entries if _column_of(e, columns) == index),
                         key=lambda e: e.y)
        if scale < 12 or sum(e.ocr_source == "ordinary_bracket_pair" for e in members) < 4:
            continue
        lines = column.lines
        body = column.body_mode
        modes = [m.center for m in column.entry_modes if m.support >= 4]
        if not modes or not body or body.support < 4 or len(lines) < 16:
            continue
        indent = body.center - min(modes)
        if not .75 * scale <= indent <= 1.6 * scale or column.left < 0:
            continue
        if gray is None:
            with image.convert("L") as raster:
                gray = np.asarray(raster)
        for pos, item in enumerate(members):
            if (not pos or item.ocr_source != "page_understanding:ordinary_layout_role"
                    or item.word or item.manually_selected or item.ocr_oversized_cjk
                    or item.ocr_single_cjk):
                continue
            i = min(range(len(lines)), key=lambda k: abs(top + lines[k].y0 - item.y))
            line = lines[i]
            y = top + line.y0
            if (not i or line.role != "entry" or abs(y - item.y) > .3 * scale
                    or y < 0 or not .5 * scale <= line.y1 - line.y0 <= 1.3 * scale):
                continue
            prior = members[pos - 1]
            patch = gray[y:top + line.y1, column.left:column.right]
            reason = _inset_reason(patch, lines, i, prior, top, scale, indent)
            if (not reason and i == len(lines) - 1 and pos == len(members) - 1
                    and item.y - prior.y > 5 * scale and line.anchor_height < .8 * scale
                    and _terminal_stroke(gray, column, y, scale)):
                reason = "terminal_stroke"
            if reason:
                rejected.add(id(item))
                events.append({"column": index, "y": int(item.y), "reason": reason})
    return [e for e in entries if id(e) not in rejected], events
