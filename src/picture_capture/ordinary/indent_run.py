"""Inspect body-indent runs in upright source pixels, without reading the text."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..illustration.detection import _rle_components

if TYPE_CHECKING:
    from ..design.page_design import ColumnDesign, LayoutLine


def _paired_dust(parts: list[tuple[int, int, int, int, int]], head: int, start: int,
                 height: int, scale: float) -> bool:
    """Two very short flecks across an otherwise white indent after resampling."""
    if len(parts) != 2:
        return False
    (x, y, r, b, _), (u, v, w, d, _) = sorted(parts)
    return (abs(x - head) <= .12 * scale and .45 * scale <= u - r
            and w <= start and start - u <= .18 * scale
            and r - x <= .16 * scale and w - u <= .1 * scale
            and .4 * height <= min(y, v) and max(b, d) <= .75 * height
            and max(b, d) - min(y, v) <= .07 * scale)


def _split_inset(parts: list[tuple[int, int, int, int, int]], head: int, start: int,
                 height: int, scale: float) -> bool:
    """Isolated pinholes between two inset rows, far from either text edge."""
    if len(parts) != 2:
        return False
    upper, lower = sorted(parts, key=lambda p: p[1])
    return (all(head + .22 * scale <= x and r <= start - .3 * scale
                and max(r - x, b - y) <= .1 * scale and area <= .004 * scale**2
                for x, y, r, b, area in parts)
            and abs(upper[0] - lower[0]) <= .08 * scale
            and upper[1] >= .4 * height and lower[3] <= .95 * height
            and lower[1] - upper[3] >= .2 * scale)


def _weak_margin(gray: np.ndarray, start: int, head: int, scale: float, inner: bool) -> bool:
    """Distinguish sparse dirt in an empty indent from printed punctuation."""
    ink = gray < 160
    text = ink[:, start:]
    if (not text[:, :round(.1 * scale)].any() or text.any(axis=0).sum() < 1.5 * scale
            or text.any(axis=1).sum() < .65 * scale):
        return False
    # Leave a narrow allowance for the ragged left edge of the body glyph.
    lane = ink[:, :start - round(.08 * scale)]
    if not 0 < lane.sum() <= .014 * scale**2:
        return False
    parts = list(_rle_components(lane))
    if _paired_dust(parts, head, start, len(ink), scale):
        return True
    if inner and _split_inset(parts, head, start, len(ink), scale):
        # Two dark dots could be an intentional colon.
        return any(not (gray[y:b, x:r] < 80).any() for x, y, r, b, _ in parts)
    left = min(x for x, *_ in parts)
    if left <= head + .2 * scale:
        # Protect a colon as well as a single dot at the head alignment.
        if len(parts) == 2:
            a, b = parts
            if (abs(a[0] - b[0]) <= .08 * scale and abs(a[1] - b[1]) >= .18 * scale
                    and min(a[-1], b[-1]) >= .002 * scale**2):
                return False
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
    ruled: set[int],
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
        if row.role != "entry" or after.role not in ("body", "entry"):
            continue
        # A verified gutter artifact can mask the true start of the preceding
        # body line. Never propagate this inference from another weak mark.
        if top + prev.y0 in ruled:
            if prev.anchor_x is None or abs(prev.anchor_x - body) > .16 * scale:
                continue
        elif prev.role != "body" or not _aligned(prev, body, scale):
            continue
        if (row.anchor_x is None
                or not _aligned(after, body if after.role == "body" else head, scale)
                or abs(row.anchor_x - body) > .16 * scale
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
            gray = np.asarray(region.convert("L"))
        if _weak_margin(gray, anchor - x0, column.left + round(head) - x0, scale,
                        inner=after.role == "body"):
            vetoes.append(y0)
    return vetoes


def continuation_end(
    column: ColumnDesign, index: int, top: int, scale: float, existing: list[int],
) -> LayoutLine | None:
    """Trace uninterrupted inset text to the next outer head in the same column."""
    body = column.body_mode.center
    prev = column.lines[index]
    for i in range(index + 1, len(column.lines)):
        line = column.lines[i]
        if not 0 <= line.y0 - prev.y1 <= .45 * scale:
            return None
        if line.role == "entry":
            return line
        if (line.role != "body" or not _aligned(line, body, scale)
                or line.has_small_prefix or line.anchor_x is None
                or abs(line.anchor_x - body) > .18 * scale
                or any(abs(top + line.y0 - y) <= .7 * scale for y in existing)):
            return None
        prev = line
    return None


def _front_mask(
    image: Image.Image, x: int, y: int, height: int, scale: float,
) -> tuple[np.ndarray, int] | None:
    """Compare the actual printed starts, independent of line-box padding."""
    width = round(1.5 * scale)
    if x < 0 or y < 1 or x + width > image.width or y + height > image.height:
        return None
    with image.crop((x, y, x + width, y + height)) as patch:
        ink = np.asarray(patch.convert("L")) < 145
    active = np.flatnonzero(ink.sum(axis=1) >= 2)
    if not active.size or active[0] > .25 * scale:
        return None
    start, stop = int(active[0]), int(active[-1]) + 1
    if not .6 * scale <= stop - start <= scale or ink[:start].any():
        return None
    front = ink[start:stop]
    if not .23 <= front.mean() <= .65 or front.any(axis=0).sum() < scale:
        return None
    return front, start


def _print_overlap(a: np.ndarray, b: np.ndarray) -> float:
    """Dice overlap. Count overhanging ink against agreement on both sides."""
    h = min(len(a), len(b))
    return 2 * np.count_nonzero(a[:h] & b[:h]) / (a.sum() + b.sum())


def repeated_start(
    image: Image.Image, column: ColumnDesign, index: int, top: int, scale: float,
    existing: list[int], head: float,
) -> int | None:
    """Recover narrow starts only when bracketed by three similar printed heads."""
    row = column.lines[index]
    if (row.role != "body" or row.has_small_prefix or not _aligned(row, head, scale)
            or getattr(row, "anchor_x", None) is None or abs(row.anchor_x - head) > .15 * scale
            or not .4 * scale <= getattr(row, "anchor_width", 0) <= .8 * scale
            or not .45 * scale <= row.anchor_height <= .78 * scale
            or any(abs(top + row.y0 - y) <= .7 * scale for y in existing)):
        return None

    def front(line: LayoutLine) -> tuple[np.ndarray, int] | None:
        return _front_mask(image, column.left + line.first_x, top + line.y0,
                           line.y1 - line.y0, scale)

    candidate = front(row)
    if candidate is None:
        return None
    mask, offset = candidate
    witnesses = 0
    for direction in (-1, 1):
        previous = row
        before = witnesses
        for step in range(1, 5):
            i = index + direction * step
            if i < 0 or i >= len(column.lines):
                break
            line = column.lines[i]
            upper, lower = (previous, line) if direction > 0 else (line, previous)
            if (not .95 * scale <= lower.y0 - upper.y0 <= 1.5 * scale
                    or not 0 <= lower.y0 - upper.y1 <= .5 * scale):
                break
            previous = line
            if line.role == "body" and _aligned(line, column.body_mode.center, scale):
                continue
            if (line.role != "entry" or not _aligned(line, head, scale)
                    or not any(abs(top + line.y0 - y) <= .26 * scale for y in existing)):
                break
            sample = front(line)
            # A detached initial can be classified as a prefix. In that
            # case insist on near-identical ink across the entire patch.
            required = .90 if line.has_small_prefix else .80
            if sample is None or _print_overlap(mask, sample[0]) < required:
                break
            witnesses += 1
            if witnesses >= 3 and direction > 0:
                return top + row.y0 + offset - 1
        if witnesses == before:
            break
    return None


def _stable_head(column: ColumnDesign, scale: float, existing: list[int]) -> float | None:
    """Only inspect isolated marks in a well-supported two-lane column."""
    body = column.body_mode
    if scale < 24 or body.support < 12 or len(existing) < 10:
        return None
    modes = [mode for mode in column.entry_modes if mode.support >= 5]
    if len(modes) != 1 or modes[0].support < 10:
        return None
    head = modes[0].center
    if not .75 * scale <= body.center - head <= 1.35 * scale:
        return None
    return head


def isolated_indent_debris(
    image: Image.Image, column: ColumnDesign, top: int, scale: float, existing: list[int],
) -> list[int]:
    """Check a spurious third start after a proven head and inset line.

    At the gutter a mark may belong to the preceding column. At the foot
    of a column a speck in the indent can become a one-off entry mode.
    Require an empty head lane, then a full-height narrow stroke at the
    preceding continuation's alignment, never a second broad word.
    """
    body = column.body_mode
    head = _stable_head(column, scale, existing)
    if head is None:
        return []
    result = []
    for i in range(2, len(column.lines)):
        start, prev, row = column.lines[i - 2:i + 1]
        if (row.role != "entry" or prev.role != "body" or start.role != "entry"
                or row.anchor_x is None or abs(row.anchor_x - body.center) > .3 * scale
                or not .15 * scale <= row.anchor_width <= .4 * scale
                or not .9 * scale <= row.anchor_height <= 1.15 * scale
                or not .9 * scale <= row.y1 - row.y0 <= 1.2 * scale
                or abs(prev.first_x - row.anchor_x) > .12 * scale
                or abs(start.first_x - head) > .18 * scale
                or not 0 < prev.y0 - start.y1 <= .5 * scale
                or not 0 < row.y0 - prev.y1 <= .5 * scale):
            continue
        gutter = row.first_x < head - 1.4 * scale and not row.has_small_prefix
        foot = (i == len(column.lines) - 1 and row.has_small_prefix
                and .4 * scale <= row.first_x - head <= .75 * scale)
        if not (foot or gutter):
            continue
        if gutter and (i + 1 == len(column.lines) or column.lines[i + 1].role != "entry"
                       or abs(column.lines[i + 1].first_x - head) > .18 * scale):
            continue
        if any((r.role == "entry") != any(abs(top + r.y0 - v) <= .26 * scale for v in existing)
               for r in (start, prev, row)):
            continue
        x = column.left + round(head - .25 * scale)
        anchor = column.left + row.anchor_x
        y, end = top + row.y0, top + row.y1
        right = anchor + round(3 * scale)
        if not (0 <= x < anchor < right <= min(column.right, image.width)
                and 0 <= y < end <= image.height):
            continue
        with image.crop((x, y, right, end)) as patch:
            ink = np.asarray(patch.convert("L")) < 160
        margin, text = ink[:, :anchor - x], ink[:, anchor - x:]
        if (text.any(axis=0).sum() < 1.5 * scale
                or text[:, :round(.4 * scale)].any(axis=1).sum() < .9 * scale):
            continue
        if foot:
            parts = list(_rle_components(margin))
            if len(parts) != 1:
                continue
            u, v, r, b, area = parts[0]
            if (abs(x + u - column.left - row.first_x) > .07 * scale
                    or v < .75 * len(ink) or r - u > .15 * scale or b - v > .12 * scale
                    or area > .012 * scale**2 or anchor - x - r < .5 * scale):
                continue
        elif margin.any():
            continue
        result.append(y)
    return result


def _fleck_before_text(
    image: Image.Image, col: ColumnDesign, row: LayoutLine, top: int, scale: float, inset: int,
) -> bool:
    """Use the next physical start instead of the possibly displaced anchor."""
    if not 1.0 * scale <= inset - row.first_x <= 1.75 * scale:
        return False
    left = col.left + row.first_x - round(.2 * scale)
    right = col.left + inset + round(3 * scale)
    y, end = top + row.y0, top + row.y1
    if not (0 <= left < right <= min(col.right, image.width) and 0 <= y < end <= image.height):
        return False
    with image.crop((left, y, right, end)) as patch:
        ink = np.asarray(patch.convert("L")) < 160
    split = col.left + inset - left - round(.15 * scale)
    ys, xs = np.nonzero(ink[:, :split])
    if (not 0 < xs.size <= .013 * scale**2
            or max(np.ptp(xs), np.ptp(ys)) + 1 > .14 * scale
            or abs(left + xs.min() - col.left - row.first_x) > .05 * scale
            or ys.min() < .4 * len(ink) or ys.max() > .8 * len(ink)):
        return False
    text = ink[:, split:]
    columns = np.flatnonzero(text.any(axis=0))
    return bool(columns.size >= 1.5 * scale and columns[0] <= .26 * scale
                and split + columns[0] - xs.max() >= scale
                and text.any(axis=1).sum() >= .62 * scale)


def outlying_flecks(
    image: Image.Image, col: ColumnDesign, top: int, scale: float, existing: list[int],
) -> list[int]:
    """Reject isolated dust outside both established lanes on a wrapped line."""
    body = col.body_mode
    head = _stable_head(col, scale, existing)
    if head is None:
        return []
    result = []
    for prev, row, after in zip(col.lines, col.lines[1:], col.lines[2:]):
        if (row.role != "entry" or after.role != "body" or prev.role not in ("body", "entry")
                or not .24 * scale <= head - row.first_x <= .55 * scale
                or abs(after.first_x - body.center) > .25 * scale
                or not 1.1 * scale <= after.first_x - row.first_x <= 1.6 * scale
                or not .8 * scale <= row.y1 - row.y0 <= 1.2 * scale
                or not 0 < row.y0 - prev.y1 <= .45 * scale
                or not 0 < after.y0 - row.y1 <= .45 * scale):
            continue
        if prev.role == "body":
            if not _aligned(prev, after.first_x, scale):
                continue
        elif not _aligned(prev, head, scale):
            continue
        if any((r.role == "entry") != any(abs(top + r.y0 - y) <= .26 * scale for y in existing)
               for r in (prev, row, after)):
            continue
        if not _fleck_before_text(image, col, row, top, scale, after.first_x):
            continue
        # A repeated hanging dot could be an intentional entry marker.
        if any(r is not row and abs(r.first_x - row.first_x) <= .12 * scale
               and _fleck_before_text(image, col, r, top, scale, after.first_x)
               for r in col.lines):
            continue
        result.append(top + row.y0)
    return result


def _margin_fragment(
    image: Image.Image, col: ColumnDesign, row: LayoutLine, top: int, scale: float, head: float,
    last: bool,
) -> bool:
    """Check the complete outer lane for a small stain separated from print."""
    anchor = col.left + row.anchor_x
    x = col.left + round(min(head, row.first_x) - .25 * scale)
    right = anchor + round(3 * scale)
    y, end = top + row.y0, top + row.y1
    if not (0 <= x < anchor < right <= min(col.right, image.width) and 1 <= y < end <= image.height):
        return False
    with image.crop((x, y - 1, right, end)) as patch:
        gray = np.asarray(patch.convert("L"))
    text = gray[1:, anchor - x:] < 160
    if (not text[:, :round(.1 * scale)].any() or text.any(axis=0).sum() < 1.5 * scale
            or text.any(axis=1).sum() < .75 * scale):
        return False
    lane = gray[:, :anchor - x - round(.1 * scale)]
    if (lane[0] < 160).any():
        return False
    parts = sorted(_rle_components(lane[1:] < 160))
    if not 1 <= len(parts) <= 2:
        return False
    u, v, r, b, area = parts[0]
    if (abs(x + u - col.left - row.first_x) > .06 * scale or area > .011 * scale**2
            or b - v > .14 * scale or r - u > .2 * scale or area >= (r - u) * (b - v)):
        return False
    if last:
        return len(parts) == 1 and .3 * scale <= v and b <= .7 * scale and r - u <= .14 * scale
    if b > .18 * scale or r - u >= 3 * (b - v):
        return False
    # Retain a lone mark near the head lane. At this alignment require
    # a second, very faint fragment farther into the otherwise empty inset.
    if len(parts) == 1:
        return row.first_x - head >= .25 * scale
    a, t, z, d, size = parts[1]
    return (a - r >= .2 * scale and t >= .4 * scale and anchor - x - z >= .35 * scale
            and size <= .003 * scale**2 and lane[t + 1:d + 1, a:z].min() >= 80)


def inset_fragments(
    image: Image.Image, col: ColumnDesign, top: int, scale: float, existing: list[int],
) -> list[int]:
    """Guard the first and last text edges when an isolated stain creates a role."""
    head = _stable_head(col, scale, existing)
    if head is None:
        return []
    result = []
    for prev, row, after in zip(col.lines, col.lines[1:], col.lines[2:]):
        if (prev.role != "body" or row.role != "entry" or row.anchor_x is None
                or abs(row.anchor_x - col.body_mode.center) > .22 * scale
                or not _aligned(prev, row.anchor_x, scale)
                or not .8 * scale <= row.y1 - row.y0 <= 1.2 * scale
                or not 0 < row.y0 - prev.y1 <= .45 * scale
                or not 0 < after.y0 - row.y1 <= .45 * scale):
            continue
        last = after.role == "entry"
        if last:
            if (row.has_small_prefix or not _aligned(after, head, scale)
                    or not .65 * scale <= head - row.first_x <= 1.05 * scale):
                continue
        elif (after.role != "body" or not row.has_small_prefix or not _aligned(after, row.anchor_x, scale)
              or not .08 * scale <= row.first_x - head <= .5 * scale):
            continue
        if any((r.role == "entry") != any(abs(top + r.y0 - y) <= .26 * scale for y in existing)
               for r in (prev, row, after)):
            continue
        if _margin_fragment(image, col, row, top, scale, head, last):
            result.append(top + row.y0)
    return result


def _high_speck(image: Image.Image, col: ColumnDesign, row: LayoutLine,
                top: int, scale: float, head: float, inset: int) -> bool:
    """Check the full gap, including the top pixels lost to line segmentation."""
    left = col.left + round(min(head, row.first_x) - .25 * scale)
    split = col.left + inset - round(.12 * scale)
    right = col.left + inset + round(3 * scale)
    y, end = top + row.y0, top + row.y1
    if not (0 <= left < split < right <= min(col.right, image.width) and 2 <= y < end <= image.height):
        return False
    with image.crop((left, y - 2, right, end)) as patch:
        ink = np.asarray(patch.convert("L")) < 160
    margin = ink[:, :split - left]
    parts = list(_rle_components(margin))
    if len(parts) != 1:
        return False
    x, a, z, b, area = parts[0]
    if (a == 0 or b - 2 > .31 * scale or abs(left + x - col.left - row.first_x) > .06 * scale
            or not 2 <= area <= .01 * scale**2 or area >= (z - x) * (b - a)
            or b - a > .12 * scale or z - x > .16 * scale
            or split - left - z < .8 * scale):
        return False
    text = ink[2:, split - left:]
    return bool(text[:, :round(.2 * scale)].any() and text.any(axis=0).sum() >= 1.5 * scale
                and text.any(axis=1).sum() >= .75 * scale)


def wrapped_specks(
    image: Image.Image, col: ColumnDesign, top: int, scale: float, existing: list[int],
) -> list[int]:
    """A tiny irregular speck between four aligned continuation lines."""
    head = _stable_head(col, scale, existing)
    if head is None:
        return []
    result = []
    for i in range(2, len(col.lines) - 2):
        row = col.lines[i]
        if (row.role != "entry" or not row.has_small_prefix or row.anchor_x is None
                or abs(row.anchor_x - col.body_mode.center) > .22 * scale
                or not .1 * scale <= abs(row.first_x - head) <= .4 * scale
                or not 1.0 * scale <= row.anchor_x - row.first_x <= 1.6 * scale
                or not .8 * scale <= row.y1 - row.y0 <= 1.2 * scale):
            continue
        run = col.lines[i - 2:i + 3]
        if (any(r is not row and (r.role != "body" or not _aligned(r, row.anchor_x, scale))
                for r in run)
                or any(not 0 < b.y0 - a.y1 <= round(.45 * scale) for a, b in zip(run, run[1:]))
                or any((r is row) != any(abs(top + r.y0 - y) <= .26 * scale for y in existing)
                       for r in run)):
            continue
        if not _high_speck(image, col, row, top, scale, head, row.anchor_x):
            continue
        if any(r is not row and abs(r.first_x - row.first_x) <= .12 * scale
               and _high_speck(image, col, r, top, scale, head, row.anchor_x) for r in col.lines):
            continue
        result.append(top + row.y0)
    return result
