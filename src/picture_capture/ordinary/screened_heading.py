"""Visual heading evidence from repeated halftone strips on marker pages."""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from ..models import AppSettings, Entry
from .numbered_heading import numbered_heading_bands
from .visual import _runs


def mixed_display_enabled(settings: AppSettings, layout: Any) -> bool:
    """Use additional heading evidence only for explicitly mixed profiles."""
    return bool(
        getattr(settings, "profile_allow_marker_prefix", False)
        and getattr(settings, "profile_cjk_allow_single_headword", True)
        and getattr(settings, "profile_symbol_inventory_enabled", False)
        and getattr(settings, "profile_symbol_inventory_version", 0) >= 1
        and str(getattr(settings, "profile_entry_marker_symbols", "") or "").strip()
        and layout.transform.kind == "identity"
    )


def _numbered_banner(band: np.ndarray, scale: float, cutoff: float) -> bool:
    """A tall label, a clear gutter and a smaller right-aligned reference."""
    height, width = band.shape
    if width < 9 * scale:
        return False
    ink = band < cutoff
    gap = ink[:, round(.52 * width):round(.72 * width)]
    if gap.mean() > .01:
        return False
    right = ink[:, -round(3 * scale):]
    rows = np.flatnonzero(right.sum(axis=1) >= max(2, scale * .12))
    return bool(rows.size and .5 * scale <= rows[-1] - rows[0] + 1 <= 1.25 * scale
                and rows[0] >= height * .18 and rows[-1] < height * .90
                and right.any(axis=0).sum() >= .7 * scale)


def _screened_rows(
    gray: np.ndarray, scale: float,
) -> tuple[list[tuple[int, bool]], list[int]]:
    """Locate pale, stippled backgrounds spanning the printed column.

    Only count isolated dots. Connected text, dark frames and solid fills
    cannot by themselves authorize a new boundary. Geometry is measured on
    the actual analysis raster, not on a resized preview. Return broken
    strips separately so they can never establish screen support.
    """
    height, width = gray.shape
    if width < scale * 6 or height < scale * 5:
        return [], []
    paper = float(np.percentile(gray[::3, ::3], 90))
    if paper < 205:
        return [], []
    mask = gray < paper - 30
    padded = np.pad(mask.astype(np.uint8), 1)
    neighbors = sum(padded[y:y + height, x:x + width] for y in range(3) for x in range(3))
    dots = mask & (neighbors <= 2)
    window = 2 * round(.24 * scale) + 1
    support = np.convolve(dots.mean(axis=1), np.ones(window) / window, mode="same")
    bands = []
    for top, bottom in _runs(support > .009):
        if bands and top - bands[-1][1] <= scale * .55:
            bands[-1] = (bands[-1][0], bottom)
        else:
            bands.append((top, bottom))
    found = []
    faded = []
    partial = []
    for top, bottom in bands:
        if not 1.75 * scale <= bottom - top <= 3.3 * scale:
            continue
        tiles = np.array_split(dots[top:bottom], 8, axis=1)
        densities = [tile.mean() for tile in tiles]
        full = sum(d >= .005 for d in densities) >= 7
        # Heavy label ink can obscure the dots under the first two tiles.
        # Require a distributed screen beyond the label and residual dots
        # under it. Never use this weaker evidence to establish a pattern.
        faded_screen = (
            min(densities[:2]) >= .003 and min(densities[2:]) >= .005
            and sum(d >= .015 for d in densities[2:]) >= 4
        )
        # Some screens disappear over a white correction patch. Require
        # isolated dots on both ends and at least five well-supported tiles.
        broken = (min(densities[:2]) >= .015
                  and sum(d >= .015 for d in densities[-3:]) >= 2
                  and sum(d >= .015 for d in densities) >= 5)
        # With an erased middle, corroborate both surviving ends as
        # regions. A single dense tile cannot stand in for a whole end.
        if (min(densities[:3]) >= .015 and max(densities[3:5]) < .005
                and min(densities[-3:]) >= .012 and sum(densities[-3:]) >= .05):
            broken = True
        # At the body boundary, the top of a strip may be clipped.
        # It must still have a continuous run of screened tiles beyond
        # the label. Only admit it as secondary evidence on a proven page.
        clipped = (top == 0 and min(densities[:2]) >= .001 and min(densities[2:]) >= .005
                   and sum(d >= .025 for d in densities[2:]) >= 5)
        if not (full or faded_screen or broken or clipped):
            continue
        # The label itself must be front-aligned, substantial dark print.
        # Its first strokes can sit several pixels below the screen edge.
        dark = gray[top:bottom, :round(scale * 5)] < paper - 100
        ys = np.flatnonzero(dark.sum(axis=1) >= max(2, scale * .12))
        if not ys.size or not 1.2 * scale <= ys[-1] - ys[0] + 1 <= 2.7 * scale:
            continue
        if not dark[:, :round(scale)].any() or dark.mean() < .045:
            continue
        y = top + int(ys[0])
        numbered = (
            ys[-1] - ys[0] + 1 >= 1.5 * scale
            and (not full or min(densities) >= .015)
            and _numbered_banner(gray[top:bottom], scale, paper - 100)
        )
        if full:
            found.append((y, numbered))
        elif numbered and faded_screen:
            faded.append((y, False))
        elif (broken and ys.size >= 1.35 * scale) or (
                clipped and ys[0] <= .25 * scale and ys[-1] - ys[0] >= 1.35 * scale):
            partial.append(y)
    if len(found) >= 2 and any(numbered for _, numbered in found):
        found = sorted(found + faded)
    return found, partial


def screened_heading_evidence(
    image: Image.Image, layout: Any, markers: list[Entry] | None = None,
) -> list[Entry]:
    """Require repeated labels or a numbered banner in a known marker lane."""
    scale = float(layout.ordinary_line_height)
    if scale < 8 or layout.transform.kind != "identity":
        return []
    top = max(0, int(layout.body_top))
    bottom = min(image.height, int(layout.body_bottom))
    found = []
    corroborated = []
    additional = []
    broken = []
    marker_columns = []
    for column in layout.columns:
        left, right = max(0, int(column.left)), min(image.width, int(column.right))
        if left >= right or top >= bottom:
            continue
        with image.crop((left, top, right, bottom)) as region:
            gray = np.asarray(region.convert("L"))
            rows, partial = _screened_rows(gray, scale)
        circle_rows = {e.y for e in markers or () if e.ocr_source == "ordinary_circle_prefix"
                       and e.x == left and top <= e.y < bottom}
        if len(circle_rows) >= 5:
            for y in partial:
                if not any(abs(top + y - other) <= .8 * scale for other in circle_rows):
                    broken.append(Entry(word="", x=left, y=top + y, ocr_source="ordinary_screened_heading"))
            screens = [y for y, _ in rows]
            bands = numbered_heading_bands(gray, scale)
            marker_columns.append((left, right - left, bands, screens, circle_rows))
        for y, numbered in rows:
            entry = Entry(word="", x=left, y=top + y, ocr_source="ordinary_screened_heading")
            found.append(entry)
            if numbered and len(circle_rows) >= 5:
                corroborated.append(entry)
    # A faded screen may leave one clean label per column. Count only
    # columns with their own marker lane, clear gutter and outer block.
    # Never use a damaged label or an inferred row to authorize another.
    paired = False
    for left, width, bands, screens, circle_rows in marker_columns:
        same_width = {x for x, w, other, *_ in marker_columns
                      if other.clear and abs(w - width) <= .5 * scale}
        overlap = any(abs(y - s) <= .8 * scale for y in bands.clear for s in screens)
        candidates = set(bands.supported(len(screens)))
        if len(same_width) >= 3 or (len(bands.clear) >= 2 and overlap):
            candidates.update(bands.clear)
        for y in sorted(candidates):
            if any(abs(top + y - other) <= .8 * scale for other in circle_rows):
                continue
            if any(abs(y - s) <= .8 * scale for s in screens):
                continue
            additional.append(Entry(word="", x=left, y=top + y, ocr_source="ordinary_numbered_heading"))
            if overlap and y in bands.clear:
                paired = True
    if len(found) >= 2 or paired:
        found.extend(e for e in broken if not any(
            e.x == other.x and abs(e.y - other.y) <= .8 * scale for other in additional))
        return found + additional
    return corroborated + additional
