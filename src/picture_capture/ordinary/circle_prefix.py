"""Recover explicitly configured circle-prefixed entries on horizontal CJK pages."""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from ..models import AppSettings, Entry
from ..visual.marker_templates import split_configured_symbols
from .bracket_pair import _strict_bracket_components


def _circle_kind(mask: np.ndarray) -> str | None:
    """Distinguish a closed annulus from a solid disk, squares and characters."""
    h, w = mask.shape
    if min(h, w) < 7 or not .80 <= w / h <= 1.23:
        return None
    yy, xx = np.indices(mask.shape)
    r2 = ((yy + .5) * 2 / h - 1) ** 2 + ((xx + .5) * 2 / w - 1) ** 2
    if mask[r2 > 1.04].mean() > .30:
        return None
    core = mask[r2 < .26].mean()
    ring = mask[(r2 > .58) & (r2 < .86)].mean()
    density = mask.mean()
    if core >= .94 and ring >= .72 and .63 <= density <= .89:
        return "filled"
    if core > .03 or ring < .55 or not .19 <= density <= .51:
        return None
    # A partial arc / capital C lacks ink on at least one central ray.
    mid = mask[h // 2]
    axis = mask[:, w // 2]
    if all(part.any() for part in (mid[:w // 2], mid[w // 2:], axis[:h // 2], axis[h // 2:])):
        return "open"
    # A pale spot can erase a pixel on exactly the tested central ray.
    # Accept only a strong annulus with ink in every angular sector.
    if ring >= .70 and mask[r2 > 1.04].mean() <= .10:
        angles = np.arctan2((yy[mask] + .5) / h - .5, (xx[mask] + .5) / w - .5)
        sectors, _ = np.histogram(angles, bins=16, range=(-np.pi, np.pi))
        if sectors.all():
            return "open"
    return None


def _column_candidates(
    ink: np.ndarray, origin: int, pitch: float, kinds: set[str], tolerance: int,
) -> list[tuple[int, int]]:
    # A one-pixel gap between the circle and the Han glyph must survive.
    # Use the same literal eight-connectivity as the bracket-pair detector.
    candidates = []
    for x, y, end, bottom, _ in _strict_bracket_components(ink[:, :origin + round(1.6 * pitch)]):
        w, h = end - x, bottom - y
        if abs(x - origin) > tolerance or min(w, h) < .49 * pitch or max(w, h) > .98 * pitch:
            continue
        kind = _circle_kind(ink[y:bottom, x:end])
        if kind not in kinds:
            continue
        # Require a neighboring glyph and a clean margin before the marker.
        neighbor = ink[y:bottom, end:end + round(1.6 * pitch)]
        if ink[y:bottom, :x].any() or neighbor.any(axis=0).sum() < .42 * pitch:
            continue
        candidates.append((x, y, h))
    if len(candidates) < 3:
        return []
    lane = float(np.median([x for x, *_ in candidates]))
    supported = [(y, h) for x, y, h in candidates if abs(x - lane) <= max(2, pitch * .2)]
    return supported if len(supported) >= 3 else []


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
            ink = np.asarray(strip.convert("L")) < 155
        for y, h in _column_candidates(ink, left - start, pitch, kinds, tolerance):
            marker_y = max(top, top + y - round((pitch - h) / 2) - 1)
            if any(left - tolerance <= item.x < right and abs(item.y - marker_y) <= pitch * .60
                   for item in result):
                continue
            result.append(Entry(word="", x=left, y=marker_y, ocr_source="ordinary_circle_prefix"))
    return result
