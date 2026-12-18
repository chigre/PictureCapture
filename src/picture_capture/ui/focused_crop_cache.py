"""Bound optional focused Review pixel retention without owning borrowed images."""
from __future__ import annotations

from PIL.Image import Image
from .focused_crop_delivery import OwnedFocusedCropPayload

# Native filter workers publish RGB Pillow crops. RGB's internal storage
# may occupy four bytes per pixel. This is a cache bound, not process RSS.
_FOCUSED_CACHE_BYTES = 96 * 1024 * 1024
_FOCUSED_CACHE_BATCHES = 4


def focused_payload_pixel_bytes(payload) -> int:
    """Conservatively count native RGB cores, retaining adapter compatibility."""
    if type(payload) not in (tuple, OwnedFocusedCropPayload) or len(payload) != 3 or type(payload[0]) is not list:
        return 0
    return sum(
        crop.width * crop.height * 4
        for crop in payload[0]
        if type(crop) is Image and crop.mode == "RGB"
    )


def store_focused_crop_payload(cache, key, payload) -> None:
    """Keep insertion order and both native pixel and legacy count bounds.

    Oversized results can still be painted by their direct delivery caller.
    Eviction only drops cache references: callers may retain borrowed crops
    or be in a synchronous paint. Do not close those pixels on their behalf.
    """
    incoming = focused_payload_pixel_bytes(payload)
    cache.pop(key, None)
    if incoming > _FOCUSED_CACHE_BYTES:
        return
    cache[key] = payload
    sizes = {item: focused_payload_pixel_bytes(value) for item, value in cache.items()}
    retained = sum(sizes.values())
    while len(cache) > _FOCUSED_CACHE_BATCHES or retained > _FOCUSED_CACHE_BYTES:
        oldest = next(iter(cache))
        cache.pop(oldest)
        retained -= sizes[oldest]
