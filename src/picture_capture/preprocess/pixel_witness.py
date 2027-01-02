"""Exact pixel witnesses used only in bounded, opt-in page analysis scopes."""
from __future__ import annotations

import hashlib


def rgb_pixel_key(image):
    # Normalization of EXIF/alpha can change physical coordinates or ink.
    # Restrict reuse to canonical opaque RGB; all other modes take the old path.
    if (image.mode != "RGB" or "transparency" in image.info
            or image.getexif().get(274, 1) != 1):
        return None
    digest = hashlib.sha256()  # hardware-accelerated on supported platforms
    rows = max(1, (4 * 1024 * 1024) // max(1, image.width * 3))
    for top in range(0, image.height, rows):
        with image.crop((0, top, image.width, min(image.height, top + rows))) as tile:
            digest.update(tile.tobytes())
    return (image.size, digest.digest())
