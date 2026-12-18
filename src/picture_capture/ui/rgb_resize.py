"""Exact RGB display and Review crop resampling, with optional gray proof."""
from __future__ import annotations

from contextlib import closing

from PIL import Image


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
        # Optional pixel proof cannot make a display/crop fail.
        return False



def resize_rgb_channels(image, size, resampling, *, grayscale=False, probe_min_pixels=None):
    """Return an owned resize; a gray shortcut is permitted only with proof."""
    can_reduce = (
        isinstance(image, Image.Image) and image.mode == "RGB"
        and size != image.size and size[0] <= image.width and size[1] <= image.height
        and resampling == Image.Resampling.LANCZOS
    )
    if (can_reduce and not grayscale and probe_min_pixels is not None
            and type(image) is Image.Image
            and image.width * image.height >= probe_min_pixels
            and size[0] <= image.width * 0.6 and size[1] <= image.height * 0.6):
        # Probe only the caller's measured large downsample threshold.
        # A sampled match is never sufficient: the full bounded proof
        # must establish equality of every pixel.
        grayscale = _is_exact_gray_rgb(image)
    if can_reduce and grayscale:
        # Canonical decode or exact pixel proof guarantees equal bands.
        # Lanczos filters each channel independently; expand after reducing.
        with closing(image.getchannel("R")) as mono:
            with closing(mono.resize(size, resampling)) as reduced:
                resized = reduced.convert("RGB")
    else:
        resized = image.resize(size, resampling)
    return resized



def resize_review_crop(image, size, resampling, *, grayscale=False):
    """Probe large independent Review strips, never infer gray from samples."""
    return resize_rgb_channels(
        image, size, resampling, grayscale=grayscale,
        probe_min_pixels=100_000,
    )
