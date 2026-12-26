from __future__ import annotations

"""Processing-core image analysis resizing and local adaptive-ink primitives.

Core wrappers supply live pixel normalization, Pillow and NumPy operations.
No page state, layout class, persistence schema or source image is relocated.
"""

from collections.abc import Callable
from typing import Any
import numpy as np
from PIL import Image, ImageFilter


def analysis_image(
    image: Image.Image,
    max_width: int,
    *,
    normalize_rgb_fn: Callable[[Image.Image], Image.Image],
    image_cls: Any = Image,
) -> tuple[Image.Image, float]:
    source = normalize_rgb_fn(image)
    transferred = False
    try:
        if source.width <= max_width:
            if source is image:
                return source.copy(), 1.0
            transferred = True
            return source, 1.0
        scale = max_width / source.width
        return source.resize((max_width, max(1, round(source.height * scale))), image_cls.Resampling.LANCZOS), scale
    finally:
        if not transferred and source is not image and isinstance(source, Image.Image):
            source.close()


def adaptive_dark_mask(
    gray_image: Image.Image,
    block_size: int,
    c_value: int,
    *,
    np_module: Any = np,
    image_filter: Any = ImageFilter,
) -> np.ndarray:
    """Create an adaptive dark-ink mask without requiring OpenCV."""
    block_size = max(3, int(block_size))
    if block_size % 2 == 0:
        block_size += 1
    radius = max(1, block_size // 2)
    # For native L images the strict comparison is exactly equivalent to
    # gray < max(local_mean - offset, 0): gray cannot be negative.
    # Keep both full-page buffers in uint8, and subtract only after clamping.
    if (np_module is np and image_filter is ImageFilter
            and type(gray_image) is Image.Image and gray_image.mode == "L"
            and type(c_value) is int and c_value <= 255):
        offset = max(0, c_value)
        gray_u8 = np.asarray(gray_image, dtype=np.uint8)
        local_u8 = np.array(gray_image.filter(ImageFilter.BoxBlur(radius)), dtype=np.uint8)
        np.maximum(local_u8, offset, out=local_u8)
        local_u8 -= offset
        return gray_u8 < local_u8
    gray = np_module.asarray(gray_image, dtype=np_module.int16)
    local_mean = np_module.asarray(gray_image.filter(image_filter.BoxBlur(radius)), dtype=np_module.int16)
    offset = max(0, int(c_value))
    # Only the standard Pillow L / NumPy path guarantees a private int16
    # conversion. Keep injected backends and unusual scalar semantics intact.
    if (np_module is np and image_filter is ImageFilter
            and type(gray_image) is Image.Image and gray_image.mode == "L"
            and offset <= 32767 and local_mean.flags.writeable):
        local_mean -= offset
        return gray < local_mean
    return gray < (local_mean - offset)
