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


def _is_exact_gray_rgb(image) -> bool:
    """Reject color cheaply; prove all bands equal with a bounded histogram."""
    # Sampling is only a rejection heuristic, never proof of monochrome.
    # A rare colored pixel anywhere, including outside the grid, must retain
    # the ordinary RGB resize path. A monochrome RGB image has <=256 colors.
    try:
        for yi in range(8):
            y = yi * (image.height - 1) // 7
            for xi in range(8):
                x = xi * (image.width - 1) // 7
                r, g, b = image.getpixel((x, y))
                if r != g or g != b:
                    return False
        colors = image.getcolors(256)
        return colors is not None and all(r == g == b for _, (r, g, b) in colors)
    except (OSError, ValueError, MemoryError):
        # This optional display optimization cannot make opening fail.
        return False


def prepare_page_display(image, size, appearance_mode, *, theme, resampling, grayscale=False, probe_gray_rgb=False):
    """Return an owned display buffer; never close the source page.

    Both initial project opening and async navigation use this path. A
    light-mode theme may return the resized buffer itself. A replacement
    or failed theme must release that intermediate exactly once.
    """
    can_reduce = (
        isinstance(image, Image.Image) and image.mode == "RGB"
        and size != image.size and size[0] <= image.width and size[1] <= image.height
        and resampling == Image.Resampling.LANCZOS
    )
    if (can_reduce and not grayscale and probe_gray_rgb and type(image) is Image.Image
            and image.width * image.height >= 8_000_000
            and size[0] <= image.width * 0.6 and size[1] <= image.height * 0.6):
        # Probe only the initial large downsample, where the measured cost
        # is amortized by avoiding two channel resizes. Do not impose the
        # full scan on normal color-page navigation.
        grayscale = _is_exact_gray_rgb(image)
    if can_reduce and grayscale:
        # The canonical decode or exact pixel proof guarantees equal bands. Lanczos is applied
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
