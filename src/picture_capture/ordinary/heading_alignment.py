"""Original-pixel checks for marker lanes and split headings on mixed marker pages."""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from ..illustration.detection import _rle_components
from ..models import AppSettings, Entry
from ..proofreading.classification import get_entry_classification, register_entry_classification
from .circle_prefix import recover_circle_prefixes
from .visual import _runs

if TYPE_CHECKING:
    from ..design.page_design import DictionaryPageLayout


def circle_lane_contradicts_shift(
    image: Image.Image, layout: DictionaryPageLayout, settings: AppSettings,
    original: list[Entry], shifted: list[Entry],
) -> bool:
    """Do not move a whole page off a repeated, configured marker lane.

    Recheck only proposed shifts. These are independent source-pixel votes:
    a mark near a different row after shifting still votes for that alignment.
    """
    circles = recover_circle_prefixes([], image, layout, settings)
    count = len(circles)
    if count < 5 or count < .35 * len(original):
        return False
    tolerance = .28 * layout.ordinary_line_height

    def votes(entries: list[Entry]) -> int:
        return sum(any(e.x == mark.x and abs(e.y - mark.y) <= tolerance
                       for e in entries) for mark in circles)

    return votes(original) >= .8 * count and votes(shifted) <= .4 * count


def _split_print_top(gray: np.ndarray, scale: float) -> int | None:
    """Distinguish two large, dark glyphs from lighter stains above the label."""
    if gray.shape[1] < 10 * scale:
        return None
    front = gray[:, :round(5 * scale)]
    parts = sorted(_rle_components(front < 105))
    # Some printed glyphs have disconnected strokes. Only unite pieces
    # with overlapping horizontal AND vertical extents. A separated accent
    # above the head must never be absorbed or used to lower its boundary.
    groups: list[tuple[int, int, int, int, int]] = []
    for x, y, r, b, area in parts:
        if area < .02 * scale**2:
            continue
        if groups:
            u, v, w, d, mass = groups[-1]
            if x < w and y < d and b > v:
                groups[-1] = (u, min(y, v), max(w, r), max(b, d), mass + area)
                continue
        groups.append((x, y, r, b, area))
    large = [(x, y, r, b) for x, y, r, b, area in groups
             if 1.25 * scale <= r - x <= 2.2 * scale
             and 1.25 * scale <= b - y <= 2.2 * scale and area >= .5 * scale**2]
    if len(large) != 2:
        return None
    (x, y, r, b), (x2, y2, _, b2) = large
    first = min(y, y2)
    if (x > .85 * scale or not 0 < x2 - r <= scale
            or abs(y - y2) > .3 * scale or abs(b - b2) > .25 * scale
            or not .4 * scale <= first <= .9 * scale or b < len(gray) - .4 * scale):
        return None
    # Never cross a dark diacritic or a real upper stroke. Require evidence
    # of a pale textured background and a small trailing reference block.
    above = front[:first]
    if ((above[:, x:r] < 80).any() or ((above < 180).mean() < .025 and (gray[:first] < 190).mean() < .08)
            or any(area >= .015 * scale**2 for *_, area in _rle_components(above < 80))):
        return None
    right = gray[first:, -round(3 * scale):] < 85
    spans = _runs(right.sum(axis=0) >= .25 * scale)
    if len(spans) < 2 or right.sum() < .25 * scale**2:
        return None
    return first - 1


def align_split_headings(
    image: Image.Image, layout: DictionaryPageLayout, entries: list[Entry],
) -> list[Entry]:
    """Repair only automatic oversized labels split across touching layout rows."""
    scale = float(layout.ordinary_line_height)
    if scale < 8 or layout.transform.kind != "identity":
        return entries
    moves: dict[int, Entry] = {}
    for column in layout.columns:
        local = [e for e in entries if e.x == column.left]
        if len(local) < 3 or column.left < 0 or column.right > image.width:
            continue
        for upper, lower in zip(column.lines, column.lines[1:]):
            if (upper.role != "entry" or lower.role != "body" or upper.y1 != lower.y0
                    or not 2 * scale <= lower.y1 - upper.y0 <= 2.8 * scale
                    or not 0 < upper.anchor_width <= 2.4 * scale
                    or lower.anchor_width < 1.2 * scale):
                continue
            top, bottom = layout.body_top + upper.y0, layout.body_top + lower.y1
            nearby = [e for e in local if top - .5 * scale <= e.y < bottom]
            if len(nearby) != 1 or top < 0 or bottom > image.height:
                continue
            entry = nearby[0]
            if (entry.word or entry.manually_selected
                    or entry.ocr_source != "page_understanding:ordinary_layout_role"
                    or abs(entry.y - top) > .25 * scale):
                continue
            # Downsampling may split a second display heading into two
            # regular rows. Require a nearby oversized witness in this lane.
            if not entry.ocr_oversized_cjk and not any(
                e.ocr_oversized_cjk and not e.manually_selected and not e.word
                and e.ocr_source == entry.ocr_source and abs(e.y - top) <= 6 * scale
                for e in local
            ):
                continue
            with image.crop((column.left, top, column.right, bottom)) as band:
                shift = _split_print_top(np.asarray(band.convert("L")), scale)
            if shift is not None and .45 * scale <= top + shift - entry.y <= scale:
                meta = get_entry_classification(entry)
                if meta.manual_override:
                    continue
                revised = replace(entry, y=top + shift)
                register_entry_classification(
                    revised, entry_source=meta.entry_source, entry_scale=meta.entry_scale,
                    detected_head_height=meta.detected_head_height, manual_override=False,
                    auto_entry_source=meta.auto_entry_source, auto_entry_scale=meta.auto_entry_scale,
                )
                moves[id(entry)] = revised
    if not moves:
        return entries
    return [moves.get(id(e), e) for e in entries]
