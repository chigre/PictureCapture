"""Visual heading evidence from repeated halftone strips on marker pages."""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from ..models import AppSettings, Entry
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


def _screened_rows(gray: np.ndarray, scale: float) -> list[int]:
    """Locate pale, stippled backgrounds spanning the printed column.

    Only count isolated dots. Connected text, dark frames and solid fills
    cannot by themselves authorize a new boundary. Geometry is measured on
    the actual analysis raster, not on a resized preview.
    """
    height, width = gray.shape
    if width < scale * 6 or height < scale * 5:
        return []
    paper = float(np.percentile(gray[::3, ::3], 90))
    if paper < 205:
        return []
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
    for top, bottom in bands:
        if not 1.75 * scale <= bottom - top <= 3.3 * scale:
            continue
        tiles = np.array_split(dots[top:bottom], 8, axis=1)
        if sum(tile.mean() >= .005 for tile in tiles) < 7:
            continue
        # The label itself must be front-aligned, substantial dark print.
        # Its first strokes can sit several pixels below the screen edge.
        dark = gray[top:bottom, :round(scale * 5)] < paper - 100
        ys = np.flatnonzero(dark.sum(axis=1) >= max(2, scale * .12))
        if not ys.size or not 1.2 * scale <= ys[-1] - ys[0] + 1 <= 2.7 * scale:
            continue
        if not dark[:, :round(scale)].any() or dark.mean() < .045:
            continue
        found.append(top + int(ys[0]))
    return found


def screened_heading_evidence(image: Image.Image, layout: Any) -> list[Entry]:
    """Offer only repeated section labels for existing physical-row fusion."""
    scale = float(layout.ordinary_line_height)
    if scale < 8 or layout.transform.kind != "identity":
        return []
    top = max(0, int(layout.body_top))
    bottom = min(image.height, int(layout.body_bottom))
    found = []
    for column in layout.columns:
        left, right = max(0, int(column.left)), min(image.width, int(column.right))
        if left >= right or top >= bottom:
            continue
        with image.crop((left, top, right, bottom)) as region:
            rows = _screened_rows(np.asarray(region.convert("L")), scale)
        for y in rows:
            found.append(Entry(word="", x=left, y=top + y, ocr_source="ordinary_screened_heading"))
    return found if len(found) >= 2 else []
