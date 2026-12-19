"""Pure off-Tk focused crop assembly and page-local row matching.

The UI workflow retains launch acknowledgement, source attestation and
publication. This module owns only independent decoded pages and crops.
"""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from ..geometry.reading_order import sort_entries_reading_order as _NATIVE_SORT
from ..io.gui_io import read_pdic as _NATIVE_READ_PDIC
from ..models import Entry
from ..preprocess.page_pixels import decoder_has_normalized_gray_pixels
from .rgb_resize import compact_review_crop, finish_compact_review_crop
from .focused_crop_delivery import OwnedFocusedCropPayload

if TYPE_CHECKING:
    from pathlib import Path
    from PIL import Image
    from ..models import AppSettings, Entry as WordEntry


def build_focused_xy_index(ordered):
    """Only index exact native integer rows in their original order."""
    if type(ordered) is not list or len(ordered) < 64:
        return None
    index = {}
    for ordinal, entry in enumerate(ordered):
        if type(entry) is not Entry or type(entry.x) is not int or type(entry.y) is not int:
            return None
        index.setdefault((entry.x, entry.y), []).append(ordinal)
    return index


def matching_focused_rows(ordered, x, y, index):
    if index is not None:
        return index.get((x, y), ())
    return [i for i, entry in enumerate(ordered) if int(entry.x) == x and int(entry.y) == y]


def prepare_focused_crop_batch(
    deps,
    targets: list[dict], pages: list[Path], settings: AppSettings,
    viewer_width: int, available_width: int, review_zoom: float,
    review_zoom_auto: bool, *, normalize_owned_decoder_rgb,
    native_normalize, native_image_module,
    source_page_index, exact_page_coordinate,
) -> tuple[list[Image.Image], float, list[tuple[int, int]]]:
    """Build filter crops off Tk so a prefetched batch can display immediately."""
    read_pdic = deps.read_pdic
    pdic_path = deps.pdic_path
    normalize_page_rgb = deps.normalize_page_rgb
    _review_crop_context = deps._review_crop_context
    sort_entries_reading_order = deps.sort_entries_reading_order
    read_page_sections = deps.read_page_sections
    column_index = deps.column_index
    _review_line_box = deps._review_line_box
    review_auto_fit_zoom = deps.review_auto_fit_zoom
    Image = deps.Image
    raw_crops: list[Image.Image] = []
    display_meta: list[tuple[int, int]] = []
    page_cache: dict[int, tuple[Image.Image, object, list[WordEntry]]] = {}
    native = Image is native_image_module and normalize_page_rgb is native_normalize
    native_rows = read_pdic is _NATIVE_READ_PDIC and sort_entries_reading_order is _NATIVE_SORT
    last_use = None
    target_counts = None
    row_indexes = {}
    gray_pages = set()
    # Only inspect exact builtin containers; custom index tokens and
    # alternate normalizers retain their original evaluation order.
    if native and type(targets) is list and all(
        type(target) is dict and type(target.get("page_index")) is int for target in targets
    ):
        last_use = {target["page_index"]: i for i, target in enumerate(targets)}
        if native_rows:
            target_counts = Counter(target["page_index"] for target in targets)
    owned_pages = {}
    retired = None
    transferred = False
    try:
        for ordinal, target in enumerate(targets):
            if retired is not None:
                page_cache.pop(retired, None)
                row_indexes.pop(retired, None)
                gray_pages.discard(retired)
                owned_pages.pop(retired).close()
                retired = None
            # The off-Tk worker is an independent crop boundary. Do not map a
            # malformed page/XY token onto a valid marker, even for direct calls.
            page_index = source_page_index(target["page_index"])
            if not 0 <= page_index < len(pages):
                raise ValueError("focused crop page index out of range")
            target_x = exact_page_coordinate(target["x"])
            target_y = exact_page_coordinate(target["y"])
            if page_index not in page_cache:
                page = pages[page_index]
                with Image.open(page) as opened:
                    if native:
                        image = normalize_owned_decoder_rgb(opened, normalize_page_rgb)
                        owned_pages[page_index] = image
                        if decoder_has_normalized_gray_pixels(opened, normalize_page_rgb):
                            gray_pages.add(page_index)
                    else:
                        image = normalize_page_rgb(opened)
                review_settings, geometry = _review_crop_context(
                    image, settings, viewer_width, page_index,
                )
                ordered = sort_entries_reading_order(
                    read_pdic(pdic_path(page)), geometry, read_page_sections(page)
                )
                page_cache[page_index] = (image, (review_settings, geometry), ordered)
                if target_counts is not None and target_counts[page_index] >= 8:
                    index = build_focused_xy_index(ordered)
                    if index is not None:
                        row_indexes[page_index] = index
            image, context, ordered = page_cache[page_index]
            if last_use is not None and last_use[page_index] == ordinal:
                retired = page_index
            review_settings, geometry = context
            matches = matching_focused_rows(ordered, target_x, target_y, row_indexes.get(page_index))
            if len(matches) > 1:
                preferred = [
                    i for i in matches
                    if str(ordered[i].word) == str(target.get("original_word") or "")
                ]
                matches = preferred or matches
            if len(matches) != 1:
                raw_crops.append(
                    Image.new("RGB", (max(40, available_width // 2), 36), "white")
                )
                display_meta.append((
                    int(target.get("column_number", 1) or 1),
                    int(target.get("sequence_number", 0) or 0),
                ))
                continue
            row = matches[0]
            entry = ordered[row]
            try:
                column_number = column_index(
                    int(entry.x), geometry, int(entry.y)
                ) + 1
            except Exception:
                column_number = 1
            display_meta.append((int(column_number), int(row + 1)))
            next_entry = ordered[row + 1] if row + 1 < len(ordered) else None
            box = _review_line_box(
                entry, geometry, image, review_settings, next_entry
            )
            if native:
                raw = image.crop(box)
                if raw.mode == "RGB":
                    raw_crops.append(raw)
                    if page_index in gray_pages:
                        compact = compact_review_crop(
                            raw, grayscale=True, zoom=max(0.01, float(review_zoom)),
                            auto_width=available_width if review_zoom_auto else None,
                        )
                        if compact is not raw:
                            raw_crops[-1] = compact
                            raw.close()
                else:
                    try:
                        raw_crops.append(raw.convert("RGB"))
                    finally:
                        raw.close()
            else:
                raw_crops.append(image.crop(box).convert("RGB"))

        # Geometry and all raw strips are independent now. Release full source
        # pages before the resampling phase, even for non-contiguous targets.
        for page_index in tuple(owned_pages):
            page_cache.pop(page_index, None)
            row_indexes.pop(page_index, None)
            owned_pages.pop(page_index).close()
        effective_zoom = max(0.01, float(review_zoom))
        if review_zoom_auto and raw_crops:
            widest = max(crop.width for crop in raw_crops)
            effective_zoom = review_auto_fit_zoom(
                widest, available_width, 0.99
            )
        if native:
            for index, crop in enumerate(raw_crops):
                size = (max(1, round(crop.width * effective_zoom)),
                        max(1, round(crop.height * effective_zoom)))
                if crop.mode == "L":
                    scaled = finish_compact_review_crop(crop, size, Image.Resampling.LANCZOS)
                    raw_crops[index] = scaled
                    crop.close()
                elif size != crop.size:
                    scaled = crop.resize(size, Image.Resampling.LANCZOS)
                    raw_crops[index] = scaled
                    crop.close()
            result = OwnedFocusedCropPayload((raw_crops, effective_zoom, display_meta))
            transferred = True
            return result
        crops = [
            crop.resize(
                (
                    max(1, round(crop.width * effective_zoom)),
                    max(1, round(crop.height * effective_zoom)),
                ),
                Image.Resampling.LANCZOS,
            )
            for crop in raw_crops
        ]
        return crops, effective_zoom, display_meta
    finally:
        for image in owned_pages.values():
            image.close()
        if native and not transferred:
            for crop in raw_crops:
                crop.close()


