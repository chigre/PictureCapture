"""Exact RGB display and Review crop resampling, with optional gray proof."""
from __future__ import annotations

from contextlib import closing, nullcontext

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



def prove_gray_downsample(image, size, resampling, *, probe_min_pixels):
    """Share the native large RGB downsample proof, never sampled-only."""
    return (probe_min_pixels is not None and type(image) is Image.Image
            and image.mode == "RGB" and "transparency" not in image.info
            and size != image.size
            and resampling == Image.Resampling.LANCZOS
            and image.width * image.height >= probe_min_pixels
            and size[0] <= image.width * 0.6 and size[1] <= image.height * 0.6
            and _is_exact_gray_rgb(image))


def proven_gray_plane(image, plane=None):
    """Borrow a caller-owned proven channel or own a new extraction.

    The caller must have established exact gray provenance from this image.
    Borrowed planes are never closed by display preparation.
    """
    if (type(plane) is Image.Image and plane.mode == "L"
            and plane.size == image.size):
        return nullcontext(plane)
    return closing(image.getchannel("R"))


def resize_rgb_channels(image, size, resampling, *, grayscale=False, probe_min_pixels=None,
                        gray_plane=None):
    """Return an owned resize; a gray shortcut is permitted only with proof."""
    can_reduce = (
        isinstance(image, Image.Image) and image.mode == "RGB"
        and size != image.size and size[0] <= image.width and size[1] <= image.height
        and resampling == Image.Resampling.LANCZOS
    )
    if can_reduce and not grayscale:
        grayscale = prove_gray_downsample(
            image, size, resampling, probe_min_pixels=probe_min_pixels,
        )
    if can_reduce and grayscale:
        # Canonical decode or exact pixel proof guarantees equal bands.
        # Lanczos filters each channel independently; expand after reducing.
        with proven_gray_plane(image, gray_plane) as mono:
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


def compact_review_crop(crop, *, grayscale, zoom, auto_width=None):
    """Borrow RGB or return a private gray strip for a likely downsample."""
    if not grayscale or type(crop) is not Image.Image or crop.mode != "RGB":
        return crop
    if auto_width is not None:
        # The canonical fit is at most one when this strip exceeds the pane.
        reducing = crop.width > auto_width
    else:
        reducing = zoom < 1.0 and (
            max(1, round(crop.width * zoom)), max(1, round(crop.height * zoom))
        ) != crop.size
    return crop.getchannel("R") if reducing else crop


def finish_compact_review_crop(crop, size, resampling, *, resize=resize_review_crop):
    """Return RGB from a private gray strip; caller retains input ownership."""
    if crop.size == size:
        return crop.convert("RGB")
    if (size[0] <= crop.width and size[1] <= crop.height
            and resampling == Image.Resampling.LANCZOS):
        with closing(crop.resize(size, resampling)) as reduced:
            return reduced.convert("RGB")
    # An injected fit can upscale; preserve the historical RGB path then.
    with closing(crop.convert("RGB")) as rgb:
        return resize(rgb, size, resampling, grayscale=True)


def dense_review_auto_fit_width(boxes):
    """Return exact widest crop width only for positive integral crop boxes."""
    widest = 0
    for box in boxes:
        if (not isinstance(box, (tuple, list)) or len(box) != 4
                or any(type(value) is not int for value in box)):
            return None
        left, top, right, bottom = box
        if right <= left or bottom <= top:
            return None
        widest = max(widest, right - left)
    return widest or None


def dense_review_gray_source(image, boxes, *, grayscale, zoom):
    """Own one gray plane for dense, proven-gray reductions only.

    The caller retains the original page. Integral, nonempty boxes retain
    Pillow crop geometry, including zero padding outside the source.
    """
    if (not grayscale or type(image) is not Image.Image
            or image.mode != "RGB" or not 0 < zoom < 1):
        return None
    area = 0
    for box in boxes:
        if not isinstance(box, (tuple, list)) or len(box) != 4 or any(type(value) is not int for value in box):
            return None
        left, top, right, bottom = box
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            return None
        if (max(1, round(width * zoom)), max(1, round(height * zoom))) == (width, height):
            return None
        area += width * height
    # A full-page channel copy is counterproductive for sparse strips.
    if area < 2 * image.width * image.height:
        return None
    return image.getchannel("R")
