"""Recover a repeated printed start mistaken for a detachable prefix."""
from __future__ import annotations

from bisect import bisect_left
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..proofreading.classification import get_entry_classification

if TYPE_CHECKING:
    from ..design.page_design import ColumnDesign, LayoutLine
    from ..models import Entry


def _sample(
    image: Image.Image, left: int, row: LayoutLine, top: int, scale: float, *, check_tip: bool = False,
    resampled: bool = False,
) -> np.ndarray | None:
    """Include enough ink beyond the first glyph to exclude a lone bullet."""
    x, y = left + row.first_x, top + row.y0
    right, bottom = x + round(1.5 * scale), top + row.y1
    pad = 2 if check_tip or resampled else 1
    if x < 0 or y < pad or right > image.width or bottom > image.height:
        return None
    with image.crop((x, y - pad, right, bottom)) as patch:
        gray = np.asarray(patch.convert("L"))
    ink = gray[pad:] < 145
    above = gray[:pad] < 145
    if above.any():
        # A narrow tip adjoining an ascender may lie just outside the
        # row. Require full separation above it and matching ink below.
        if resampled:
            tip = np.flatnonzero(above[-1])
            if (above[0].any() or not 1 <= tip.size <= 2 or np.ptp(tip) > 1
                    or not ink[0, tip].all()):
                return None
        elif not check_tip or above.sum() != 1 or not (above[-1] & ink[0]).any():
            return None
    if resampled:
        # A separate speck before the glyph can shift the entire sample.
        # Never trim a touching stroke or an ordinary narrow initial.
        blanks = np.flatnonzero(~ink.any(axis=0))
        if blanks.size and blanks[0] <= .08 * scale:
            start = int(blanks[0])
            speck = np.nonzero(ink[:, :start])[0]
            rest = np.flatnonzero(ink[:, start:].any(axis=0))
            if (0 < speck.size <= .008 * scale**2 and np.ptp(speck) <= .12 * scale
                    and rest.size):
                shift = start + int(rest[0])
                if shift <= .13 * scale:
                    ink = np.pad(ink[:, shift:], ((0, 0), (0, shift)))
    if (not .23 <= ink.mean() <= .60
            or ink.any(axis=0).sum() < scale):
        return None
    return ink


def _same_print(a: np.ndarray, b: np.ndarray, tolerance: int, *, allow_x_shift: bool = False) -> bool:
    """Require heavy overlap even counting ink outside the shared height."""
    required = .85 * (a.sum() + b.sum()) / 2
    for shift in range(-tolerance, tolerance + 1):
        first, second = max(0, shift), max(0, -shift)
        size = min(len(a) - first, len(b) - second)
        u, v = a[first:first + size], b[second:second + size]
        if np.count_nonzero(u & v) >= required:
            return True
        if allow_x_shift and (
            np.count_nonzero(u[:, 1:] & v[:, :-1]) >= required
            or np.count_nonzero(u[:, :-1] & v[:, 1:]) >= required
        ):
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


def _inset_text(image: Image.Image, col: ColumnDesign, row: LayoutLine, top: int, scale: float) -> bool:
    """Reject empty or clipped inset lanes before consulting the other column."""
    left = col.left + row.first_x
    right = left + round(2 * scale)
    start, end = top + row.y0, top + row.y1
    if not (0 <= left < right <= min(col.right, image.width) and 0 <= start < end <= image.height):
        return False
    with image.crop((left, start, right, end)) as patch:
        ink = np.asarray(patch.convert("L")) < 160
    return bool(ink[:, :round(.15 * scale)].any() and ink.any(axis=1).sum() >= .45 * scale)


def depleted_starts(
    image: Image.Image, col: ColumnDesign, peer: ColumnDesign, top: int, scale: float,
    entries: list[Entry],
) -> list[int]:
    """Use the facing column only when a dense lane lost every entry role.

    A repeated initial can dominate the body-mode estimate. Require two
    separate physical alignments, agreement with the other column's indent,
    and actual headword ink from that column for each restored line.
    """
    lines = col.lines
    if (len(lines) < 30 or col.entry_modes or not peer.body_mode
            or col.body_mode.support < .65 * len(lines)
            or abs(col.body_mode.center) > .35 * scale
            or abs((peer.right - peer.left) - (col.right - col.left)) > scale
            or any(r.role != "body" for r in lines)
            or any(b.y0 < a.y1 for a, b in zip(lines, lines[1:]))
            or any(col.left - .35 * scale <= e.x < col.right for e in entries)):
        return []
    modes = [m for m in peer.entry_modes if m.support >= 10]
    if len(modes) != 1 or peer.body_mode.support < 10:
        return []
    step = peer.body_mode.center - modes[0].center
    if not .8 * scale <= step <= 1.35 * scale:
        return []
    outer = []
    inner = []
    for row in lines:
        dx = row.first_x - col.body_mode.center
        if abs(dx) <= .16 * scale:
            outer.append(row)
        elif abs(dx - step) <= .18 * scale:
            inner.append(row)
        else:
            return []
    if (len(inner) < 5 or len(outer) < .65 * len(lines)
            or sum(r.has_small_prefix for r in outer) < .7 * len(outer)):
        return []
    confirmed = _confirmed_starts([e for e in entries if e.x == peer.left])
    samples = []
    for r in peer.lines:
        if (r.role == "entry" and abs(r.first_x - modes[0].center) <= .3 * scale
                and any(abs(top + r.y0 - y) <= .26 * scale for y in confirmed)):
            mask = _sample(image, peer.left, r, top, scale)
            if mask is not None:
                samples.append(mask)
    if len(samples) < 10:
        return []
    # Bound comparisons for unusually long scanned columns.
    samples = samples[::1 + (len(samples) - 1) // 48]

    def votes(row: LayoutLine) -> int:
        if not .8 * scale <= row.y1 - row.y0 <= 1.25 * scale:
            return 0
        candidate = _sample(image, col.left, row, top, scale)
        if candidate is None:
            return 0
        count = 0
        for mask in samples:
            if _same_print(candidate, mask, round(.22 * scale)):
                count += 1
                if count >= 3:
                    break
        return count

    # A shared prefix on inset lines suggests a list or repeated prose.
    if any(not _inset_text(image, col, r, top, scale) or votes(r) for r in inner):
        return []
    support = [votes(r) for r in outer]
    if sum(v == 3 for v in support) < .65 * len(outer):
        return []
    return [top + r.y0 - 1 for r, v in zip(outer, support) if v]


def resampled_starts(
    image: Image.Image, col: ColumnDesign, top: int, scale: float, local: list[Entry],
    recovered: list[int],
) -> list[int]:
    """Recheck short gaps using the local printed edge on skewed scans.

    Require separate physical insets and automatic entries on both sides.
    The immediate neighbors may use a different face or contain a speck,
    so check each missing row against nearby confirmed print independently.
    """
    lines = col.lines
    modes = [m for m in col.entry_modes if m.support >= 10]
    if (scale < 24 or len(modes) != 1 or col.body_mode.support < 12
            or sum(m.support >= 5 for m in col.entry_modes) != 1):
        return []
    head, body = modes[0].center, col.body_mode.center
    if (not .75 * scale <= body - head <= 1.35 * scale
            or sum(r.role == "body" and abs(r.first_x - body) <= .26 * scale
                   for r in lines) < 5):
        return []
    confirmed = _confirmed_starts(local)
    if len(confirmed) < 10:
        return []
    confirmed.sort()

    def confirmed_at(y: int) -> bool:
        i = bisect_left(confirmed, y - .26 * scale)
        return i < len(confirmed) and confirmed[i] <= y + .26 * scale

    witnesses = {i for i, r in enumerate(lines) if r.role == "entry"
                 and .75 * scale <= r.y1 - r.y0 <= 1.3 * scale and confirmed_at(top + r.y0)}
    samples: dict[int, np.ndarray | None] = {}

    def mask(i: int) -> np.ndarray | None:
        if col.left + lines[i].first_x + round(1.5 * scale) > col.right:
            return None
        if i not in samples:
            samples[i] = _sample(image, col.left, lines[i], top, scale, resampled=True)
        return samples[i]

    def outer(row: LayoutLine, edge: int) -> bool:
        if (row.role != "body" or row.anchor_x is None
                or abs(row.first_x - edge) > .16 * scale
                or not .65 * scale <= row.anchor_height <= 1.15 * scale
                or row.anchor_width < 1.15 * scale):
            return False
        dx = row.anchor_x - row.first_x
        return .4 * scale <= dx <= .85 * scale if row.has_small_prefix else abs(dx) <= .15 * scale

    def supported(i: int, start: int, end: int) -> bool:
        candidate = mask(i)
        if candidate is None:
            return False
        before = after = 0
        for j in range(max(0, start - 7), min(len(lines), end + 7)):
            if j not in witnesses or abs(lines[j].first_x - lines[i].first_x) > .18 * scale:
                continue
            peer = mask(j)
            if peer is None or not _same_print(candidate, peer, round(.22 * scale), allow_x_shift=True):
                continue
            before += j < start
            after += j >= end
            if before and after and before + after >= 4:
                return True
        return False

    found = []
    for start in range(1, len(lines) - 1):
        if start - 1 not in witnesses or lines[start].role != "body":
            continue
        edge = lines[start - 1].first_x
        if abs(edge - head) > .4 * scale:
            continue
        end = start
        while end < len(lines) and end - start < 3 and outer(lines[end], edge):
            end += 1
        if start == end:
            continue
        stop = end
        while stop < len(lines) and stop - end < 2 and lines[stop].role == "body":
            if not .85 * scale <= lines[stop].first_x - edge <= 1.4 * scale:
                break
            stop += 1
        if stop not in witnesses or abs(lines[stop].first_x - edge) > .16 * scale:
            continue
        run = lines[start - 1:stop + 1]
        if (any(not .75 * scale <= r.y1 - r.y0 <= 1.3 * scale for r in run)
                or any(not 0 < b.y0 - a.y1 <= .45 * scale for a, b in zip(run, run[1:]))
                or any(abs(top + r.y0 - e.y) <= .7 * scale for r in run[1:-1] for e in local)
                or any(abs(top + r.y0 - y) <= .7 * scale for r in run[1:-1] for y in recovered)):
            continue
        if all(supported(i, start, end) for i in range(start, end)):
            found.extend(top + r.y0 - 1 for r in lines[start:end])
    return found
