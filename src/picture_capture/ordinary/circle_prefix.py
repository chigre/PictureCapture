"""Recover explicitly configured circle-prefixed entries on horizontal CJK pages."""
from __future__ import annotations

from math import ceil
from typing import Any

import numpy as np
from PIL import Image

from ..models import AppSettings, Entry
from ..visual.marker_templates import split_configured_symbols
from .bracket_pair import _strict_bracket_components
from .circle_shape import sampled_peers


def _full_circumference(mask: np.ndarray) -> bool:
    h, w = mask.shape
    yy, xx = np.nonzero(mask)
    angles = np.arctan2((yy + .5) / h - .5, (xx + .5) / w - .5)
    sectors, _ = np.histogram(angles, bins=16, range=(-np.pi, np.pi))
    return bool(sectors.all())


def _upright(mask: np.ndarray) -> bool:
    """Reject italic loops whose ink leans systematically across the row."""
    y, x = np.nonzero(mask)
    if not x.size:
        return False
    dx, dy = x - x.mean(), y - y.mean()
    return bool(abs(dx @ dy) <= .25 * np.linalg.norm(dx) * np.linalg.norm(dy))


def _circle_kind(mask: np.ndarray, *, retry: bool = False) -> str | None:
    """Distinguish a closed annulus from a solid disk, squares and characters."""
    h, w = mask.shape
    if min(h, w) < 7 or not .80 <= w / h <= 1.23:
        return None
    yy, xx = np.indices(mask.shape)
    r2 = ((yy + .5) * 2 / h - 1) ** 2 + ((xx + .5) * 2 / w - 1) ** 2
    if mask[r2 > 1.04].mean() > (.36 if retry else .30):
        return None
    core = mask[r2 < .26].mean()
    ring = mask[(r2 > .58) & (r2 < .86)].mean()
    density = mask.mean()
    if core >= .94 and ring >= .72 and .63 <= density <= .89:
        return "filled"
    if core > .03 or ring < .55 or not .19 <= density <= .51 or not _upright(mask):
        return None
    # A partial arc / capital C lacks ink on at least one central ray.
    mid = mask[h // 2]
    axis = mask[:, w // 2]
    if all(part.any() for part in (mid[:w // 2], mid[w // 2:], axis[:h // 2], axis[h // 2:])):
        return "open"
    # A pale spot can erase a pixel on exactly the tested central ray.
    # Accept only a strong annulus with ink in every angular sector.
    if ring >= .70 and mask[r2 > 1.04].mean() <= .10:
        if _full_circumference(mask):
            return "open"
    return None


def _lane_ring(gray: np.ndarray) -> bool:
    """Recheck an isolated, lane-sized loop without growing the component."""
    mark = gray < 155
    dark = gray < 132
    if not (_full_circumference(dark) and _upright(dark)):
        return False
    if _circle_kind(mark, retry=True) == "open":
        return True
    # Repair one pale pixel along a central ray only when bracketed
    # by ink across that ray. Never widen the measured box or fill a gap
    # across white paper. Horizontal and vertical dropouts are equivalent.
    for axis, strong, tones in ((mark, dark, gray), (mark.T, dark.T, gray.T)):
        mid = len(axis) // 2
        gap = ~axis[mid] & (tones[mid] < 190) & axis[mid - 1] & axis[mid + 1]
        gap &= strong[mid - 1] | strong[mid + 1]
        if gap.sum() != 1:
            continue
        repaired = axis.copy()
        repaired[mid] |= gap
        if _circle_kind(repaired) == "open":
            return True
    return False


def _small_disk(gray: np.ndarray) -> bool:
    """Fit an antialiased disk to ink mass, not the integer box aspect ratio."""
    h, w = gray.shape
    if min(h, w) < 7 or max(h, w) > 11 or abs(w - h) > 2:
        return False
    # A thresholded 8-pixel disk may measure 7 by 9 after resampling.
    # Require intermediate edge tones and an almost black interior.
    if np.count_nonzero((gray > 20) & (gray < 220)) < min(h, w):
        return False
    ink = (255 - gray) / 255.
    if not .58 <= ink.mean() <= .84:
        return False
    area = ink.sum()
    y, x = np.indices(gray.shape)
    radius = np.sqrt(area / np.pi)
    distance = np.hypot(x - (ink * x).sum() / area, y - (ink * y).sum() / area)
    if ink[distance < .64 * radius].min() < .86:
        return False
    predicted = np.clip(radius + .5 - distance, 0, 1)
    return bool(np.abs(predicted - ink).sum() <= .12 * area)


def _small_printed_ring(gray: np.ndarray) -> bool:
    """Verify a lane-sized antialiased ring when a binary ray lost its ink.

    On a small scan one pixel can cover most of the printed stroke. Keep
    the measured box and require grayscale support around the entire rim,
    including at the four axes. Do not complete a white gap.
    """
    h, w = gray.shape
    if not (8 <= min(h, w) and max(h, w) <= 12 and abs(h - w) <= 1):
        return False
    mark = gray < 155
    if (not .24 <= mark.mean() <= .5 or not _upright(mark)
            or np.count_nonzero((gray >= 155) & (gray < 230)) < 3):
        return False
    mid, axis = gray[h // 2], gray[:, w // 2]
    if any(part.min() >= 205 for part in (mid[:w // 2], mid[w // 2:], axis[:h // 2], axis[h // 2:])):
        return False
    y, x = np.indices(gray.shape)
    y, x = (y + .5) * 2 / h - 1, (x + .5) * 2 / w - 1
    radius = np.hypot(x, y)
    if (gray[radius < .45].min() < 190 or gray[radius > 1.08].mean() < 200
            or gray[(radius > .72) & (radius < .93)].mean() > 145):
        return False
    rim = (radius >= .58) & (radius <= 1.16)
    sectors = np.floor((np.arctan2(y[rim], x[rim]) + np.pi) * 8 / np.pi).astype(int) % 16
    darkest = np.full(16, 255, dtype=np.uint8)
    np.minimum.at(darkest, sectors, gray[rim])
    return bool(darkest.max() < 185 and (darkest < 145).sum() >= 14)


def _faded_outline(
    gray: np.ndarray, x: int, y: int, w: int, h: int,
) -> tuple[int, int, int, int] | None:
    """Rejoin pale edge pixels only inside a one-pixel border of a tiny ring."""
    if min(w, h) < 8 or max(w, h) > 11 or x < 2 or y < 2:
        return None
    crop = gray[y - 2:y + h + 2, x - 2:x + w + 2]
    if crop.shape != (h + 4, w + 4):
        return None
    # The original dark box must stay entirely inside a single, closed
    # lighter component. Reject runs extending into surrounding text.
    # A second threshold can recover a very faint outer edge. The
    # independent grayscale rim test still requires dark ink in every sector.
    for cutoff in (185, 205):
        light = crop < cutoff
        for a, b, r, d, area in _strict_bracket_components(light):
            if not (1 <= a <= 2 and 1 <= b <= 2 and w + 2 <= r <= w + 3 and h + 2 <= d <= h + 3):
                continue
            if r - a == w and d - b == h:
                continue
            patch = crop[b:d, a:r]
            mask = patch < cutoff
            if area == mask.sum() and _circle_kind(mask) == "open" and _small_printed_ring(patch):
                return x + a - 2, y + b - 2, r - a, d - b
    return None


def _touching_ring(
    ink: np.ndarray, x: int, y: int, bottom: int, width: int, height: int,
) -> tuple[int, int] | None:
    """Split only at the measured diameter, with a narrow midline bridge."""
    end = x + width
    prefix = ink[y:bottom, x:end]
    rows = np.flatnonzero(prefix.any(axis=1))
    if not rows.size:
        return None
    start = y + int(rows[0])
    stop = y + int(rows[-1]) + 1
    h = stop - start
    if abs(h - height) > max(1, height * .12):
        return None
    # A nearby stem, underline or adjacent row is not a joining stroke.
    join = np.flatnonzero(ink[start:stop, end - 1] & ink[start:stop, end])
    if not join.size or join.size > .35 * h or join[0] < .2 * h or join[-1] >= .8 * h:
        return None
    mark = ink[start:stop, x:end]
    if _circle_kind(mark) != "open":
        return None
    # Require a complete circumference even when all four axes have ink.
    return (start, h) if _full_circumference(mark) else None


def _lane_outline(
    gray: np.ndarray, box: tuple[int, int, int, int],
    sample: tuple[int, int, int], tolerance: float,
) -> tuple[int, int, int, int] | None:
    """Check the recovered box against the original lane and diameter."""
    x, _, w, h = box
    center, width, height = sample
    if abs(x - center) > 2 or abs(w - width) > 2 or abs(h - height) > 2:
        return None
    outline = _faded_outline(gray, *box)
    if outline is None:
        return None
    a, _, rw, rh = outline
    if abs(a - center) > tolerance or abs(rw - width) > 1 or abs(rh - height) > 1:
        return None
    return outline


def _column_candidates(
    gray: np.ndarray, origin: int, pitch: float, kinds: set[str], tolerance: int,
) -> list[tuple[int, int]]:
    ink = gray < 155

    def at_front(x: int, y: int, end: int, bottom: int) -> bool:
        neighbor = ink[y:bottom, end:end + round(1.6 * pitch)]
        return not ink[y:bottom, :x].any() and neighbor.any(axis=0).sum() >= .42 * pitch

    # Anchor the lane with isolated binary shapes. Independent grayscale
    # fits never vote for the touching-ring and dropout repair passes.
    candidates = []
    pending = []
    retry = []
    mixed = {"filled", "open"} <= kinds
    for x, y, end, bottom, _ in _strict_bracket_components(ink[:, :origin + round(1.6 * pitch)]):
        w, h = end - x, bottom - y
        if abs(x - origin) > tolerance or min(w, h) < .45 * pitch or h > 1.35 * pitch:
            continue
        regular_size = min(w, h) >= .49 * pitch
        kind = _circle_kind(ink[y:bottom, x:end]) if regular_size and max(w, h) <= .98 * pitch else None
        if (mixed and kind == "open" and h > .78 * pitch
                and (gray[y:bottom, x:end] < 110).sum() >= h
                and not _upright(gray[y:bottom, x:end] < 110)
                and not _small_printed_ring(gray[y:bottom, x:end])):
            # The diagonal of an italic capital O is more apparent at
            # the dark core of its stroke than at its feathered edge.
            # Uneven inking can also tilt the dark core. Keep a small
            # ring if its grayscale rim is supported in all 16 sectors.
            continue
        if kind in kinds and at_front(x, y, end, bottom):
            candidates.append((x, y, w, h, kind))
        else:
            if kind is None and regular_size:
                pending.append((x, y, w, h))
            # A pale rim may break into two dark components. Fit their
            # union only if the whole foreground is still marker-sized.
            if mixed and max(w, h) <= .84 * pitch:
                earlier = np.flatnonzero(ink[y:bottom, :x].any(axis=0))
                start = int(earlier[0]) if earlier.size else x
                if (abs(start - origin) <= tolerance and end - start <= .84 * pitch
                        and ink[y:bottom, end:end + round(1.6 * pitch)].any(axis=0).sum() >= .55 * pitch):
                    retry.append((start, y, end - start, h))
    if not candidates:
        return []
    lane = float(np.median([x for x, *_ in candidates]))
    supported = [c for c in candidates if abs(c[0] - lane) <= max(2, ceil(pitch * .2))]
    if not supported:
        return []
    sampled = sampled_peers(gray, pitch, supported, retry)
    if len(supported) < 3:
        return sorted({(y, h) for _, y, _, h, _ in supported + sampled}) if sampled else []
    found = []
    pending_matches = []
    for kind in kinds:
        samples = [(x, w, h) for x, _, w, h, k in supported if k == kind]
        # Even if only one solid mark survived thresholding, a strongly
        # supported lane and an independent disk fit can confirm a peer.
        if kind == "filled" and samples:
            cx, dw, dh = np.median(samples, axis=0)
            for x, y, w, h in pending:
                if (abs(x - cx) <= max(1, .1 * pitch) and abs(w - dw) <= 1
                        and abs(h - dh) <= 1 and at_front(x, y, x + w, y + h)
                        and _small_disk(gray[y:y + h, x:x + w])):
                    pending_matches.append((y, h))
        # A small lowercase loop can be perfectly round. Compare it only
        # against other intact instances of the same configured mark.
        # Two matching rings plus a solid prefix can corroborate a
        # complete, expanded outline, never a touching or broken loop.
        minimum = 2 if kind == "open" and any(k == "filled" for *_, k in supported) else 3
        if len(samples) < minimum:
            found.extend((y, h) for _, y, _, h, k in supported if k == kind)
            continue
        center, width, height = (round(float(v)) for v in np.median(samples, axis=0))
        intact = [(y, h) for _, y, w, h, k in supported
                  if k == kind and (kind != "open" or (
                      (w >= .8 * width or h >= .8 * height)
                      and (not mixed or w * h >= .62 * width * height)))]
        found.extend(intact)
        if len(intact) < minimum:
            continue
        for x, y, w, h in pending:
            near = abs(x - center) <= max(1, pitch * .10)
            if kind == "open":
                if len(intact) >= 3 and near and w >= width + .35 * pitch:
                    ring = _touching_ring(ink, x, y, y + h, width, height)
                    if ring:
                        start, diameter = ring
                        if at_front(x, start, x + width, start + diameter):
                            pending_matches.append(ring)
                    continue
                if (len(intact) >= 3 and near and abs(w - width) <= 1 and abs(h - height) <= 1
                        and at_front(x, y, x + w, y + h)):
                    patch = gray[y:y + h, x:x + w]
                    if _lane_ring(patch) or _small_printed_ring(patch):
                        pending_matches.append((y, h))
                        continue
                outline = _lane_outline(
                    gray, (x, y, w, h), (center, width, height), max(1, pitch * .10),
                )
                if outline is not None:
                    a, b, rw, rh = outline
                    if at_front(a, b, a + rw, b + rh):
                        pending_matches.append((b, rh))
            elif (near and kind == "filled" and abs(w - width) <= max(1, width * .2)
                  and abs(h - height) <= max(1, round(height * .15))):
                # Recheck a dense blob without moving the measured box.
                blob = gray[y:y + h, x:x + w]
                if (ink[y:y + h, x:x + w].mean() >= .63
                        and _circle_kind(blob < 132) == "filled"
                        and at_front(x, y, x + w, y + h)):
                    pending_matches.append((y, h))
    if len(found) < 3:
        return []
    accepted = set(found + pending_matches)
    for _, y, _, h, _ in sampled:
        if not any(abs(y - top) <= 1 for top, _ in accepted):
            accepted.add((y, h))
    return sorted(accepted)


def recover_circle_prefixes(
    entries: list[Entry], image: Image.Image, layout: Any, settings: AppSettings,
) -> list[Entry]:
    """Add only repeated marker-lane evidence, never replace an existing line."""
    if (not settings.profile_allow_marker_prefix or not settings.profile_symbol_inventory_enabled
            or settings.profile_symbol_inventory_version < 1
            or layout.transform.kind != "identity"):
        return entries
    symbols = set(split_configured_symbols(settings.profile_entry_marker_symbols))
    kinds = set()
    if symbols.intersection("○◯◦"):
        kinds.add("open")
    if symbols.intersection("●•"):
        kinds.add("filled")
    pitch = float(layout.ordinary_line_height)
    if not kinds or pitch < 8:
        return entries
    result = list(entries)
    tolerance = max(2, round(pitch * min(.45, settings.profile_symbol_lane_tolerance_percent / 100)))
    top, bottom = max(0, int(layout.body_top)), min(image.height, int(layout.body_bottom))
    for column in layout.columns:
        left, right = int(column.left), int(column.right)
        start, stop = max(0, left - tolerance - 1), min(right, left + round(4 * pitch))
        if stop - start < 3 * pitch or bottom <= top:
            continue
        with image.crop((start, top, stop, bottom)) as strip:
            gray = np.asarray(strip.convert("L"))
        for y, h in _column_candidates(gray, left - start, pitch, kinds, tolerance):
            marker_y = max(top, top + y - round((pitch - h) / 2) - 1)
            if any(left - tolerance <= item.x < right and abs(item.y - marker_y) <= pitch * .60
                   for item in result):
                continue
            result.append(Entry(word="", x=left, y=marker_y, ocr_source="ordinary_circle_prefix"))
    return result
