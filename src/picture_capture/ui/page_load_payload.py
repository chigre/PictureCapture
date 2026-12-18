"""Explicit ownership of a page decoder's private Pillow buffers.

The asynchronous page controller and project opener create this payload.
The queue dispatcher releases unadopted buffers after delivery or invalidation.
The current main image may have been adopted even if a later Tk callback
raises; never close that image.
"""
from __future__ import annotations

import json
from contextlib import closing

from PIL import Image


def ocr_mapping_rows(value) -> list[dict]:
    """An optional cache contains JSON arrays of objects, not arbitrary iterables."""
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def read_optional_page_ocr(path, *, json_module=json) -> dict:
    """Read the optional OCR snapshot once; a malformed cache is a miss."""
    try:
        loaded = json_module.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    for field in ("review_candidates", "final_entries"):
        if field in loaded:
            loaded[field] = ocr_mapping_rows(loaded[field])
    return loaded


def prepare_page_display(image, size, appearance_mode, *, theme, resampling, grayscale=False):
    """Return an owned display buffer; never close the source page.

    Both initial project opening and async navigation use this path. A
    light-mode theme may return the resized buffer itself. A replacement
    or failed theme must release that intermediate exactly once.
    """
    if (grayscale and isinstance(image, Image.Image) and image.mode == "RGB"
            and size != image.size and size[0] <= image.width and size[1] <= image.height
            and resampling == Image.Resampling.LANCZOS):
        # The canonical decode guarantees equal bands. Lanczos is applied
        # independently per channel; expand only after reducing the image.
        with closing(image.getchannel("R")) as mono:
            with closing(mono.resize(size, resampling)) as reduced:
                resized = reduced.convert("RGB")
    else:
        resized = image.resize(size, resampling)
    display = None
    try:
        display = theme(resized, appearance_mode)
        return display
    finally:
        if resized is not image and resized is not display:
            resized.close()


class PageLoadPayload(dict):
    """Dict-compatible result; only image/display_image are owned here."""

    def release_unadopted(self, current_image=None) -> None:
        if getattr(self, "_released", False):
            return
        self._released = True
        owned = {id(image): image for image in
                 (self.get("image"), self.get("display_image"))
                 if isinstance(image, Image.Image) and image is not current_image}
        for image in owned.values():
            image.close()



def release_page_worker_result(key, result, current_image=None) -> None:
    """Recognize only the two built-in result shapes; leave injected data alone."""
    if key == "page-load":
        payload = result
    elif key == "project-load" and isinstance(result, tuple) and len(result) == 5:
        payload = result[2]
    else:
        return
    if isinstance(payload, PageLoadPayload):
        payload.release_unadopted(current_image)
