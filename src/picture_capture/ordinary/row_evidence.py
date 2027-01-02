"""Check for marginal marks mistaken for row starts on indented CJK pages."""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..illustration.detection import _rle_components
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
    top: int, scale: int, indent: float, *, previous_inset: bool = False,
) -> str | None:
    """Compare local anchors, since the column's mode centers include drift."""
    line = lines[i]
    if prior.ocr_source == "ordinary_bracket_pair":
        j = i - 1
        if j and (previous_inset or lines[j].role == "body"):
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


def _gutter_title(
    gray: np.ndarray, layout: DictionaryPageLayout, index: int, scale: int,
) -> int:
    """Count leading slices of a single, isolated, gutter-centred glyph."""
    if not index:
        return 0
    column = layout.columns[index]
    other = layout.columns[index - 1]
    a, second = column.lines[:2]
    count = 2 if second.y0 - a.y1 <= .4 * scale else 1
    b, following = column.lines[count - 1:count + 1]
    if (not other.lines or a.role != "entry" or b.role != "entry"
            or b.y1 > 4 * scale or following.y0 - b.y1 < 3 * scale
            or other.lines[0].y0 - b.y1 < 3 * scale):
        return 0
    # Only the last stroke of the title may reach this column. Include
    # the top of the printed letter even when it starts above body_top.
    top = max(0, layout.body_top - round(.6 * scale))
    offset = layout.body_top - top
    region = gray[top:layout.body_top + b.y1 + 2 * scale, other.left:column.right]
    components = _rle_components(region < 155)
    substantial = [box for box in components if box[4] >= .1 * scale ** 2]
    if len(substantial) != 1:
        return 0
    x, y, right, bottom, _ = substantial[0]
    center = (column.left + other.right) / 2
    if (
        abs(other.left + (x + right) / 2 - center) < .4 * scale
        and 1.5 * scale <= right - x <= 4 * scale
        and 2 * scale <= bottom - y <= 4 * scale
        and y <= offset + a.y0 + .2 * scale and bottom >= offset + b.y1 - .2 * scale
        and other.left + x < other.right and other.left + right > column.left
    ):
        return count
    return 0


def _crosses_baseline(
    gray: np.ndarray, column: ColumnDesign, i: int, top: int, scale: int,
) -> bool:
    """One wide component straddles the split and text starts only below it."""
    upper, lower = column.lines[i - 1:i + 1]
    y = top + upper.y0
    seam = lower.y0 - upper.y0
    ink = gray[y:top + lower.y1, column.left:column.right] < 155
    rest = ink[:, round(3.3 * scale):]
    if seam < .6 * scale or rest[:seam - round(.25 * scale)].any() or rest[seam:].any(axis=0).sum() < scale:
        return False
    return any(
        left < .4 * scale and right - left >= 1.8 * scale
        and t <= seam - .4 * scale and b >= seam + .6 * scale
        and area > .5 * scale ** 2
        for left, t, right, b, area in _rle_components(ink[:, :3 * scale])
    )


def _split_head_top(
    gray: np.ndarray, column: ColumnDesign, top: int, scale: int,
) -> int | None:
    """A sparse opening character can split into two roles at one baseline."""
    upper, lower = column.lines[:2]
    if (top + upper.y0 < 0 or upper.role != "body" or upper.y1 != lower.y0
            or not 1.6 * scale <= lower.y1 - upper.y0 <= 2.5 * scale
            or not .6 * scale <= lower.y0 - upper.y0 <= 1.3 * scale):
        return None
    y = top + upper.y0
    x = column.left
    glyph = gray[y:top + lower.y1, x:x + 4 * scale] < 150
    # At least two tall strokes cross the supposed separator. The head
    # stands alone above a baseline carrying independent pronunciation ink.
    tall = [(l, t, r, b) for l, t, r, b, area in _rle_components(glyph)
            if b - t >= 1.5 * scale and area >= .2 * scale ** 2]
    if len(tall) < 2:
        return None
    start, end = min(box[0] for box in tall), max(box[2] for box in tall)
    if start > .35 * scale or not 1.5 * scale <= end - start <= 3 * scale:
        return None
    rest = gray[y:top + lower.y1, x + 4 * scale:column.right] < 150
    seam = lower.y0 - upper.y0
    if rest[:seam - 2].any() or rest[seam:].any(axis=0).sum() < scale:
        return None
    return y + min(box[1] for box in tall) - 1


def _crossed_body_rows(
    gray: np.ndarray, column: ColumnDesign, top: int, scale: int,
) -> set[int]:
    """Find a single pen trail crossing consecutive, otherwise inset rows."""
    lines = column.lines
    left = column.left
    crossed = set()
    for i in range(1, len(lines) - 2):
        before = lines[i - 1]
        if before.role != "body" or before.anchor_x is None or before.anchor_x < .75 * scale:
            continue
        j = i
        while j < len(lines) and lines[j].role == "entry" and lines[j].first_x < 0:
            j += 1
        if not 2 <= j - i <= 4 or j == len(lines):
            continue
        after = lines[j]
        if (after.role != "body" or after.anchor_x is None
                or abs(before.anchor_x - after.anchor_x) > .2 * scale
                or not all(.8 * scale <= lines[k].y0 - lines[k - 1].y0 <= 1.55 * scale
                           for k in range(i, j + 1))):
            continue
        # Require text on every row at the locally observed body start.
        body_x = min(before.anchor_x, after.anchor_x)
        edge = left + body_x - round(.2 * scale)
        for row in lines[i:j]:
            text = gray[top + row.y0:top + row.y1, edge:column.right] < 140
            active = np.flatnonzero(text.sum(axis=0) >= .12 * scale)
            if active.size < 4 * scale or active[0] > .45 * scale:
                break
        else:
            y = top + lines[i].y0
            end = top + lines[j - 1].y1
            ink = gray[y:end, left - scale:edge] < 175
            rows, xs = np.nonzero(ink)
            first = xs[rows < scale]
            last = xs[rows >= end - y - scale]
            # A second stroke alongside the trail may be a real bracket.
            # Check the whole span, including gaps between ink segments.
            occupied = np.flatnonzero(ink.any(axis=1))
            if (not first.size or not last.size or occupied.size < 1.5 * scale
                    or np.diff(occupied).max() > .2 * scale):
                continue
            trail = ink[occupied]
            lo = trail.argmax(axis=1)
            hi = trail.shape[1] - trail[:, ::-1].argmax(axis=1)
            centers = (lo + hi) / 2
            if (np.median(first) > 1.1 * scale and np.median(last) < .6 * scale
                    and np.max(hi - lo) < .65 * scale
                    and np.max(np.abs(np.diff(centers))) < .25 * scale
                    and np.max(centers - np.minimum.accumulate(centers)) < .2 * scale):
                crossed.update(range(i, j))
    return crossed


def correct_margin_artifacts(
    image: Image.Image, settings: AppSettings, layout: DictionaryPageLayout, entries: list[Entry],
) -> tuple[list[Entry], list[dict[str, int | str]]]:
    """Only correct unconfirmed Layout roles in a well-supported bracket column."""
    columns = list(layout.columns)
    if (len(columns) < 2 or not uses_cjk_role_model(settings)
            or getattr(layout, "indent_type", "") != "body"
            or layout.transform.kind != "identity"):
        return list(entries), []
    scale = round(getattr(layout, "ordinary_line_height", 0))
    if scale < 12:
        return list(entries), []
    top = int(getattr(layout, "body_top", 0))
    gray = None
    revised = {}
    rejected = set()
    events = []
    for index, column in enumerate(columns):
        members = sorted((e for e in entries if _column_of(e, columns) == index),
                         key=lambda e: e.y)
        if sum(e.ocr_source == "ordinary_bracket_pair" for e in members) < 4:
            continue
        lines = column.lines
        body = column.body_mode
        modes = [m.center for m in column.entry_modes if m.support >= 4]
        if not modes or not body or body.support < 4 or len(lines) < 16:
            continue
        indent = body.center - min(modes)
        if not .75 * scale <= indent <= 1.6 * scale or column.left < scale:
            continue
        if gray is None:
            with image.convert("L") as raster:
                gray = np.asarray(raster)
        title = _gutter_title(gray, layout, index, scale)
        crossed = _crossed_body_rows(gray, column, top, scale)
        outside_rows = set()
        for pos, item in enumerate(members):
            if (item.ocr_source != "page_understanding:ordinary_layout_role"
                    or item.word or item.manually_selected or item.ocr_oversized_cjk
                    or item.ocr_single_cjk):
                continue
            i = min(range(len(lines)), key=lambda k: abs(top + lines[k].y0 - item.y))
            line = lines[i]
            y = top + line.y0
            if line.role != "entry" or abs(y - item.y) > .3 * scale or y < 0:
                continue
            if i < title:
                rejected.add(id(item))
                events.append({"column": index, "y": int(item.y), "reason": "gutter_title"})
                continue
            if line.y1 - line.y0 < .5 * scale:
                if (pos + 1 < len(members) and members[pos + 1].ocr_oversized_cjk
                        and 0 < members[pos + 1].y - item.y < .5 * scale
                        and line.anchor_x is None):
                    tiny = gray[y:top + line.y1, column.left:column.right] < 175
                    if 0 < tiny.any(axis=0).sum() <= .12 * scale:
                        rejected.add(id(item))
                        events.append({"column": index, "y": int(item.y), "reason": "speck"})
                continue
            if line.y1 - line.y0 > round(1.3 * scale):
                continue
            if not pos and i == 1 and settings.profile_cjk_allow_single_headword:
                start = _split_head_top(gray, column, top, scale)
                if start is not None:
                    revised[id(item)] = replace(item, y=max(0, start))
                    events.append({"column": index, "y": int(item.y), "new_y": max(0, start),
                                   "reason": "split_head"})
                    continue
            if (i == title + 1 and pos and settings.profile_cjk_allow_single_headword
                    and lines[i - 1].role == "entry" and lines[i - 1].y1 == line.y0
                    and abs(top + lines[i - 1].y0 - members[pos - 1].y) <= .3 * scale
                    and min(line.anchor_width, lines[i - 1].anchor_width) >= 1.8 * scale
                    and _crosses_baseline(gray, column, i, top, scale)):
                reason = "split_duplicate"
            elif i in crossed:
                reason = "crossed_body"
            elif pos and i:
                patch = gray[y:top + line.y1, column.left:column.right]
                previous_inset = (pos >= 2 and i >= 2
                                  and (i - 1, id(members[pos - 1])) in outside_rows)
                prior = members[pos - 2 if previous_inset else pos - 1]
                reason = _inset_reason(patch, lines, i, prior, top, scale, indent,
                                       previous_inset=previous_inset)
                if reason == "outside_mark":
                    outside_rows.add((i, id(item)))
            else:
                continue
            if (not reason and pos and i == len(lines) - 1 and pos == len(members) - 1
                    and item.y - members[pos - 1].y > 5 * scale and line.anchor_height < .8 * scale
                    and _terminal_stroke(gray, column, y, scale)):
                reason = "terminal_stroke"
            if reason:
                rejected.add(id(item))
                events.append({"column": index, "y": int(item.y), "reason": reason})
    return [revised.get(id(e), e) for e in entries if id(e) not in rejected], events
