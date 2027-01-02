"""Check consecutive Latin headwords against their printed indentation."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..illustration.detection import _rle_components
from ..models import Entry
from ..proofreading.classification import get_entry_classification
from .dense_indent import dense_starts, depleted_starts, repeated_outer_words, resampled_starts, wrapped_initials
from .indent_run import (
    continuation_end, continuation_noise, inset_fragments, isolated_indent_debris, outlying_flecks, repeated_start,
    wrapped_specks,
)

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


def _interrupted_heads(
    image: Image.Image, column: ColumnDesign, top: int, scale: float, existing: list[int],
) -> list[int]:
    """Recover an isolated body classification inside a run of short bold heads."""
    modes = [m for m in column.entry_modes if m.support >= 5]
    if len(modes) != 1 or not .5 * scale <= column.body_mode.center - modes[0].center <= 1.2 * scale:
        return []
    found = []
    # Scan each five-line window once. A joined word may be one line
    # away from the end of the run. Still require four confirmed heads
    # and at least one on either side of the candidate.
    for i in range(len(column.lines) - 4):
        run = column.lines[i:i + 5]
        if run[0].role != "entry" or run[-1].role != "entry":
            continue
        gaps = [r for r in run[1:-1] if r.role == "body"]
        if len(gaps) != 1:
            continue
        row = gaps[0]
        if row.has_small_prefix or top + row.y0 - 1 in found:
            continue
        if row is not run[2]:
            if (row.anchor_x is None or abs(row.anchor_x - modes[0].center) > .12 * scale
                    or row.anchor_width < 1.25 * scale or row.anchor_height < .65 * scale
                    or sum(r.has_small_prefix for r in run) > 1):
                continue
        elif any(r.has_small_prefix for r in run):
            continue
        if any(abs(r.first_x - modes[0].center) > .15 * scale
               or not .75 * scale <= r.y1 - r.y0 <= 1.3 * scale
               or not .45 * scale <= r.anchor_height <= 1.1 * scale
               for r in run):
            continue
        if any(not .95 * scale <= b.y0 - a.y0 <= 1.5 * scale
               or not 0 < b.y0 - a.y1 <= .45 * scale for a, b in zip(run, run[1:])):
            continue
        if any(abs(top + row.y0 - v) <= .7 * scale for v in existing):
            continue
        if any(r.role != "entry" or not any(abs(top + r.y0 - v) <= .26 * scale for v in existing)
               for r in run if r is not row):
            continue
        if all(_bold_front(image, column.left + r.first_x, top + r.y0, r.y1 - r.y0, scale)
               for r in run):
            found.append(top + row.y0 - 1)
    for index, candidate in enumerate(column.lines):
        y = repeated_start(image, column, index, top, scale, existing, modes[0].center)
        if y is None or any(abs(y - v) <= .7 * scale for v in found):
            continue
        if _bold_front(image, column.left + candidate.first_x, top + candidate.y0,
                       candidate.y1 - candidate.y0, scale):
            found.append(y)
    return found


def _missing_starts(
    image: Image.Image, column: ColumnDesign, top: int, scale: float, existing: list[int],
) -> list[int]:
    """An outer row wrongly merged with its inset continuation."""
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
                or row.has_small_prefix
                or abs(row.first_x - head) > .15 * scale
                or abs(row.first_x - prev.first_x) > .15 * scale
                or abs(follow.first_x - body) > .18 * scale
                or not .45 * scale <= row.anchor_height <= 1.1 * scale
                or not .8 * scale <= row.y1 - row.y0 <= 1.3 * scale
                or not 0 < row.y0 - prev.y1 < .45 * scale
                or not 0 <= follow.y0 - row.y1 < .45 * scale):
            continue
        long_run = after.role != "entry"
        if long_run:
            # Beyond one inset row require a wide, independently aligned
            # word and an unbroken run of confirmed body starts.
            if row.anchor_width < 1.25 * scale or prev.anchor_width < 1.25 * scale:
                continue
            after = continuation_end(column, i, top, scale, existing)
            if after is None:
                continue
        if abs(after.first_x - head) > .2 * scale:
            continue
        y = top + row.y0
        if (any(abs(y - v) <= .7 * scale for v in existing)
                or not all(any(abs(top + r.y0 - v) <= .26 * scale for v in existing)
                           for r in (prev, after))):
            continue
        # A tall component can be a joined word or a full-height body glyph.
        # Require a wide outer anchor and matching bold heads on both sides,
        # contrasting with a lighter inner continuation.
        if long_run or row.anchor_height > .8 * scale:
            if (row.anchor_width < 1.25 * scale or row.anchor_x is None
                    or not .65 * scale <= follow.y1 - follow.y0 <= 1.35 * scale
                    or abs(row.anchor_x - head) > .15 * scale
                    or any(r.has_small_prefix for r in (prev, after))
                    or not all(_bold_front(image, column.left + r.first_x, top + r.y0,
                                           r.y1 - r.y0, scale) for r in (prev, after))
                    or _bold_front(image, column.left + follow.first_x, top + follow.y0,
                                   follow.y1 - follow.y0, scale)):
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


def _scattered_specks(
    image: Image.Image, column: ColumnDesign, top: int, scale: float, index: int,
) -> bool:
    """Require a continuation aligned with the next row behind split, tiny flecks."""
    if scale < 28 or index + 2 >= len(column.lines):
        return False
    prev, row, following = column.lines[index:index + 3]
    if (not row.has_small_prefix or row.anchor_x is None or following.role != "body"
            or not .7 * scale <= row.anchor_height <= 1.25 * scale
            or not .75 * scale <= row.y1 - row.y0 <= 1.3 * scale
            or not 0 <= following.y0 - row.y1 <= .45 * scale
            or not 0 <= row.y0 - prev.y1 <= .45 * scale):
        return False
    modes = [m for m in column.entry_modes if m.support >= 5]
    if len(modes) != 1:
        return False
    head, body = modes[0].center, column.body_mode.center
    if (not .5 * scale <= body - head <= 1.2 * scale
            or abs(prev.first_x - head) > .18 * scale
            or abs(row.first_x - head) > .2 * scale
            or abs(row.anchor_x - body) > .12 * scale
            or abs(following.first_x - body) > .18 * scale):
        return False
    x0 = column.left + round(head - .3 * scale)
    anchor = column.left + row.anchor_x
    x1 = anchor + round(3 * scale)
    y0, y1 = top + row.y0, top + row.y1
    if not (0 <= x0 < anchor < x1 <= min(image.width, column.right)
            and 0 <= y0 < y1 <= image.height):
        return False
    with image.crop((x0, y0, x1, y1)) as region:
        ink = np.asarray(region.convert("L")) < 160
    start = anchor - x0
    # A single compact dot, dash or deliberate prefix is ambiguous. Only
    # reject separate fragments with negligible combined ink and no stroke
    # reaching the body. Check the untrimmed lane, including above the mark.
    lane = ink[:, :start - round(.1 * scale)]
    ys, xs = np.nonzero(lane)
    if (not xs.size or xs.size > .006 * scale**2
            or np.ptp(xs) > .16 * scale or np.ptp(ys) > .12 * scale
            or ys.min() < .45 * len(ink) or ys.max() >= .93 * len(ink)
            or not (np.diff(np.unique(xs)) > 1).any()
            or start - xs.max() < .4 * scale):
        return False
    text = ink[:, start:]
    return bool(text[:, :round(.15 * scale)].any() and text.any(axis=0).sum() >= 1.5 * scale
                and text.any(axis=1).sum() >= .65 * scale)


def _scattered_rule_margin(printed: np.ndarray, start: int, head: int, scale: float) -> bool:
    """Accept only tiny, isolated bleed between a clear head lane and inset text."""
    if not 0 < head < start < printed.shape[1]:
        return False
    before = printed[:, :start]
    if not 0 < before.sum() <= .01 * scale**2:
        return False
    # Retain any independent ink at the expected head position, any broad
    # punctuation, and any fragment touching the estimated text edge.
    return (all(x >= head + .15 * scale and r < start
                and r - x <= .06 * scale and b - t <= .12 * scale
                and size <= .005 * scale**2
                for x, t, r, b, size in _rle_components(before))
            and printed[:, start:start + round(.08 * scale)].any())


def _ruled_gutter_continuations(
    image: Image.Image, column: ColumnDesign, top: int, scale: float,
) -> list[int]:
    """Reject debris beside a continuous gutter rule, never the rule alone."""
    body = column.body_mode.center
    heads = [m for m in column.entry_modes if m.support >= 5
             and .5 * scale <= body - m.center <= 1.15 * scale]
    if len(heads) != 1 or scale < 18:
        return []
    head = heads[0].center
    result = []
    for row in column.lines:
        if (row.role != "entry" or not .65 * scale <= head - row.first_x <= 1.6 * scale
                or not .65 * scale <= row.y1 - row.y0 <= 1.35 * scale):
            continue
        # Inspect several rows, not just an isolated vertical glyph.
        x = column.left + row.first_x
        x0, x1 = x - round(.4 * scale), column.left + round(body + 5 * scale)
        pad = round(1.5 * scale)
        y0, y1 = top + row.y0 - pad, top + row.y1 + pad
        if x0 < 0 or x1 > column.right or x1 > image.width or y0 < 0 or y1 > image.height:
            continue
        with image.crop((x0, y0, x1, y1)) as region:
            ink = np.asarray(region.convert("L")) < 160
        mark = x - x0
        rules = np.flatnonzero(ink[:, :mark].mean(axis=0) >= .80)
        if (not rules.size or rules.size > .15 * scale or mark - rules[-1] > .24 * scale
                or np.ptp(rules) >= .15 * scale):
            continue
        row_ink = ink[pad:-pad]
        lane = mark + round(.24 * scale)
        dirt = row_ink[:, mark:lane]
        if not 0 < dirt.sum() <= .026 * scale**2:
            continue
        # Even a small separate symbol in the outer lane protects the row.
        printed = row_ink[:, lane:]
        origin = x0 + lane - column.left
        anchor = row.anchor_x
        if (anchor is not None and abs(anchor - body) <= .16 * scale
                and _scattered_rule_margin(printed, anchor - origin, round(head) - origin, scale)):
            printed = printed[:, anchor - origin:]
            origin = anchor
        xs = np.flatnonzero(printed.any(axis=0))
        if (xs.size >= scale and printed.any(axis=1).sum() >= .55 * scale
                and -.16 * scale <= origin + xs[0] - body <= .46 * scale):
            result.append(top + row.y0)
    return result


def _spanning_initial(image: Image.Image, layout: DictionaryPageLayout, scale: float) -> int | None:
    """Reject the clipped foot of a display glyph spanning the gutter.

    A chapter initial may start above the estimated body top. Insist on a
    single connected shape in the original image and a shared, much lower
    start of both text columns. Keep column-local heads and short entries.
    """
    if len(layout.columns) != 2:
        return None
    # A column with no usable body model may have no line geometry.
    if any(getattr(col, "body_mode", None) is None for col in layout.columns):
        return None
    left, right = layout.columns
    if (not left.lines or len(right.lines) < 2 or not 0 < right.left - left.right <= 3 * scale
            or min(left.right - left.left, right.right - right.left) < 7 * scale):
        return None
    row, following = right.lines[:2]
    if (row.role != "entry" or not 0 <= row.y0 <= scale
            or not .5 * scale <= -row.first_x <= 2 * scale
            or not .6 * scale <= row.y1 - row.y0 <= 1.4 * scale
            or abs(left.lines[0].y0 - following.y0) > .6 * scale
            or min(left.lines[0].y0, following.y0) - row.y1 < 3 * scale):
        return None
    y = layout.body_top + row.y0
    start, end = y - round(5 * scale), layout.body_top + row.y1 + round(2 * scale)
    if not 0 <= start < end <= image.height:
        return None
    with image.crop((0, start, image.width, end)) as band:
        ink = np.asarray(band.convert("L")) < 160
    # Exclude text bands, ruling, clipped shapes and detached captions.
    columns = np.flatnonzero(ink.any(axis=0))
    if (not columns.size or columns[-1] - columns[0] > 6 * scale
            or columns[0] > left.right - .25 * scale or columns[-1] < right.left + .25 * scale
            or abs((columns[0] + columns[-1] - left.right - right.left) / 2) > .5 * scale):
        return None
    parts = list(_rle_components(ink[:, columns[0]:columns[-1] + 1]))
    if len(parts) != 1:
        return None
    x, a, z, b, area = parts[0]
    if (a < .5 * scale or not 2.4 * scale <= b - a <= 5 * scale
            or not .55 <= (z - x) / (b - a) <= 1.6
            or not .08 <= area / ((z - x) * (b - a)) <= .65
            or abs(start + b - layout.body_top - row.y1) > .25 * scale):
        return None
    return y


def _automatic(entry: Entry) -> bool:
    return (entry.ocr_source == "page_understanding:ordinary_layout_role"
            and not (entry.word or entry.manually_selected or entry.ocr_single_cjk
                     or entry.ocr_oversized_cjk))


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
    initial = _spanning_initial(image, layout, scale)
    for col_index, col in enumerate(layout.columns):
        body = getattr(col, "body_mode", None)
        if body is None or body.support < 6 or col.right - col.left < 7 * scale:
            continue
        local = [e for e in entries if e.x == col.left]
        existing = [e.y for e in local]
        missing = _missing_starts(image, col, top, scale, existing)
        extra = _interrupted_heads(image, col, top, scale, existing)
        extra.extend(dense_starts(image, col, top, scale, local))
        if not local and len(layout.columns) == 2:
            peer = layout.columns[1 - col_index]
            extra.extend(depleted_starts(image, col, peer, top, scale, entries))
        extra.extend(wrapped_initials(image, col, top, scale, local))
        extra.extend(repeated_outer_words(image, col, top, scale, local))
        extra.extend(resampled_starts(image, col, top, scale, local, missing + extra))
        for y in extra:
            if not any(abs(y - v) <= .7 * scale for v in missing):
                missing.append(y)
        for y in missing:
            added.append(Entry("", col.left, y, ocr_source="ordinary_bold_indent",
                               issue_type="ORDINARY_BOLD_INDENT"))
        vetoes = _ruled_gutter_continuations(image, col, top, scale) if col_index else []
        ruled = {y for y in vetoes if not any(abs(e.y - y) <= .26 * scale and not _automatic(e)
                                              for e in local)}
        if col_index == 1 and initial is not None:
            vetoes.append(initial)
        vetoes.extend(continuation_noise(image, col, top, scale, existing, ruled))
        vetoes.extend(isolated_indent_debris(image, col, top, scale, existing))
        vetoes.extend(outlying_flecks(image, col, top, scale, existing))
        vetoes.extend(inset_fragments(image, col, top, scale, existing))
        vetoes.extend(wrapped_specks(image, col, top, scale, existing))
        for index, (upper, lower) in enumerate(zip(col.lines, col.lines[1:])):
            if upper.role != "entry" or lower.role != "entry":
                continue
            y = _prefix_spill(image, col.left, top, body.center, scale, upper, lower)
            if y is None and _scattered_specks(image, col, top, scale, index):
                y = top + lower.y0
            if y is None or not all(any(abs(e.y - top - r.y0) <= .26 * scale for e in local)
                                    for r in (upper, lower)):
                continue
            vetoes.append(y)
        for entry in local:
            if (_automatic(entry) and any(abs(entry.y - y) <= .26 * scale for y in vetoes)
                    and not get_entry_classification(entry).manual_override):
                rejected.add(id(entry))
    if not added and not rejected:
        return entries
    return [e for e in entries if id(e) not in rejected] + added
