"""Explicit ownership of a page decoder's private Pillow buffers.

The asynchronous page controller and project opener create this payload.
The queue dispatcher releases unadopted buffers after delivery or invalidation.
The current main image may have been adopted even if a later Tk callback
raises; never close that image.
"""
from __future__ import annotations

from PIL import Image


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
