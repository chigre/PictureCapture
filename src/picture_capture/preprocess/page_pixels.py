from __future__ import annotations

"""Coordinate-preserving page pixel primitives.

These helpers own EXIF orientation, white-backed alpha compositing and the
historical uint8 local ink predicate. They never resize, deskew, mutate source
scans, construct OCR engines or apply higher-level denoising policy.
The shared analysis_image owner re-exports the exact function objects.
"""

from collections.abc import Iterator
from contextlib import nullcontext

import numpy as np
from PIL import ExifTags, Image, ImageFilter, ImageOps


def _indexed_palette_proves_gray(image: Image.Image, palette) -> bool:
    """Prove every decoded index maps to an equal-channel RGB palette entry."""
    if (not palette or len(palette) % 3 or len(palette) > 768
            or not all(palette[i] == palette[i + 1] == palette[i + 2]
                       for i in range(0, len(palette), 3))):
        return False
    # A complete palette covers every possible byte. Short palettes require
    # a bound on the actual indices; never infer the treatment of missing
    # entries, or use samples to establish monochrome pixels.
    try:
        return len(palette) == 768 or image.getextrema()[1] < len(palette) // 3
    except (OSError, ValueError, MemoryError, TypeError):
        return False


def _normalize_binary_transparent_indexed_png(image: Image.Image, *, owned_gray_proof=False) -> Image.Image | None:
    """Expand a white-backed binary transparent PNG without a page-sized RGBA.

    An RGB palette plus exactly one fully transparent index has a simple
    per-index compositing result. Change that palette entry to white on a
    private P-mode copy, or on the exclusively owned decoder which will
    immediately be retired, then expand to RGB once. The public normalizer
    never mutates caller pixels, palette or metadata. Complex alpha tables,
    animated PNGs, other formats and orientations keep the old path.
    """
    if image.mode != "P" or getattr(image, "format", None) != "PNG":
        return None
    from PIL.PngImagePlugin import PngImageFile

    if type(image) is not PngImageFile or getattr(image, "n_frames", 1) != 1:
        return None
    image.load()
    transparency = image.info.get("transparency")
    if (image.mode != "P" or image.palette is None or image.palette.mode != "RGB"
            or type(transparency) is not int or not 0 <= transparency <= 255
            or image.getexif().get(ExifTags.Base.Orientation, 1) != 1):
        return None
    palette = image.getpalette("RGB")
    if (not palette or len(palette) % 3 or len(palette) > 768
            or transparency * 3 + 3 > len(palette)):
        return None
    palette[transparency * 3:transparency * 3 + 3] = [255, 255, 255]
    gray = owned_gray_proof and _indexed_palette_proves_gray(image, palette)
    # Only the owned decoder adapter requests owned_gray_proof. It closes
    # the decoder immediately after normalization. For a writable, unmapped
    # decoder we can update its palette without cloning a full index plane.
    # Public normalization and any read-only/mapped decoder retain the copy.
    can_reuse = (owned_gray_proof and not image.readonly
                 and getattr(image, "map", None) is None)
    with (nullcontext(image) if can_reuse else image.copy()) as indexed:
        indexed.info.pop("transparency", None)
        indexed.putpalette(palette, rawmode="RGB")
        result = indexed.convert("RGB")
        # The historical opaque white canvas has no inherited source metadata.
        result.info.clear()
        if owned_gray_proof:
            # This is private decoder state, not source metadata and not a
            # mutable property of a live image. Publish only after successful
            # canonical normalization; the adapter immediately retires it.
            image._pc_owned_indexed_gray = gray
        return result


def _normalize_indexed_alpha_table_png(image: Image.Image, *, owned_gray_proof=False) -> Image.Image | None:
    """Composite each palette entry once for a native, unrotated PNG alpha table.

    An omitted alpha entry is opaque. Reject malformed/short palettes that
    do not cover the decoded indices rather than guessing Pillow's fallback.
    The public path never changes the caller's palette, pixels or metadata.
    """
    if image.mode != "P" or getattr(image, "format", None) != "PNG":
        return None
    from PIL.PngImagePlugin import PngImageFile

    if type(image) is not PngImageFile or getattr(image, "n_frames", 1) != 1:
        return None
    # Pillow 13.1 moves multivalue PNG tRNS into an RGBA palette rather
    # than info["transparency"]. Both representations carry the same alpha.
    # Avoid repeating load/palette work for ordinary and binary-alpha PNGs.
    if (type(image.info.get("transparency")) is not bytes
            and getattr(image.palette, "mode", None) != "RGBA"):
        return None
    image.load()
    if (image.mode != "P" or image.palette is None
            or image.getexif().get(ExifTags.Base.Orientation, 1) != 1):
        return None
    if image.palette.mode == "RGBA" and "transparency" not in image.info:
        rgba = image.getpalette("RGBA")
        if not rgba or len(rgba) % 4 or len(rgba) > 1024:
            return None
        alpha = bytes(rgba[3::4])
        palette = [component for i in range(0, len(rgba), 4)
                   for component in rgba[i:i + 3]]
    elif image.palette.mode == "RGB":
        alpha = image.info.get("transparency")
        if type(alpha) is not bytes or not 0 < len(alpha) <= 256:
            return None
        palette = image.getpalette("RGB")
    else:
        return None
    if not palette or len(palette) % 3 or len(palette) > 768:
        return None
    count = len(palette) // 3
    if len(alpha) > count:
        return None
    try:
        if count < 256 and image.getextrema()[1] >= count:
            return None
    except (OSError, ValueError, MemoryError, TypeError):
        return None
    for index, opacity in enumerate(alpha):
        if opacity == 255:
            continue
        start = 3 * index
        palette[start:start + 3] = [
            (component * opacity + 255 * (255 - opacity) + 127) // 255
            for component in palette[start:start + 3]
        ]
    gray = owned_gray_proof and all(palette[i] == palette[i + 1] == palette[i + 2]
                                   for i in range(0, len(palette), 3))
    can_reuse = (owned_gray_proof and not image.readonly
                 and getattr(image, "map", None) is None)
    with (nullcontext(image) if can_reuse else image.copy()) as indexed:
        indexed.info.pop("transparency", None)
        indexed.putpalette(palette, rawmode="RGB")
        result = indexed.convert("RGB")
        result.info.clear()
        if owned_gray_proof:
            image._pc_owned_indexed_gray = gray
        return result


def normalize_page_rgb(image: Image.Image) -> Image.Image:
    """Return a detached, EXIF-oriented RGB page image.

    Any image carrying transparency (RGBA/LA/P with transparency, etc.) is
    composited onto an opaque white page *before* RGB conversion.  This keeps
    display, OCR, separator detection and Y refinement on the same pixels and
    avoids transparent PNGs becoming dark when alpha is discarded.

    For ordinary opaque RGB pages, pixel values are preserved exactly.
    """
    indexed = _normalize_binary_transparent_indexed_png(image)
    if indexed is None:
        indexed = _normalize_indexed_alpha_table_png(image)
    if indexed is not None:
        return indexed
    # Unrotated gray/alpha scans already detach their pixels during RGB
    # conversion or white compositing. Avoid cloning a full scan before that
    # operation. Keep the EXIF helper for every other mode/orientation; in
    # particular converting indexed transparency can mutate the input palette.
    oriented = None
    if image.mode in {"1", "L", "LA", "RGBA"}:
        image.load()  # Some decoders expose EXIF/alpha only after load.
        if (image.mode in {"1", "L", "LA", "RGBA"}
                and "transparency" not in image.info
                and image.getexif().get(ExifTags.Base.Orientation, 1) == 1):
            oriented = image
    if oriented is None:
        oriented = ImageOps.exif_transpose(image)
    transferred = False
    try:
        has_alpha = ("A" in oriented.getbands() or "transparency" in oriented.info
                     or (oriented.mode == "P"
                         and getattr(oriented.palette, "mode", None) == "RGBA"))
        if has_alpha:
            if oriented.mode == "LA":
                # White compositing is channel-independent. Keep the gray
                # and alpha planes compact instead of expanding the full
                # page to RGBA before producing its canonical RGB pixels.
                with (oriented.getchannel("L") as luminance,
                      oriented.getchannel("A") as alpha,
                      Image.new("L", oriented.size, 255) as gray):
                    gray.paste(luminance, (0, 0), alpha)
                    return gray.convert("RGB")
            rgba = oriented if oriented.mode == "RGBA" else oriented.convert("RGBA")
            try:
                # Over an opaque white background, RGB paste with the RGBA
                # alpha mask has the same channel rounding as alpha_composite.
                # Avoid a full RGBA copy, composite and final RGB conversion.
                white = Image.new("RGB", rgba.size, (255, 255, 255))
                try:
                    white.paste(rgba, (0, 0), rgba)
                except BaseException:
                    white.close()
                    raise
                return white
            finally:
                if rgba is not oriented:
                    rgba.close()
        if oriented.mode == "RGB":
            if oriented is image:
                return image.copy()
            # exif_transpose already allocated a detached RGB image.
            # Transfer ownership instead of copying every full-resolution page.
            transferred = True
            return oriented
        return oriented.convert("RGB")
    finally:
        if not transferred and oriented is not image:
            oriented.close()


def is_plain_normalized_rgb(image, normalize_rgb_fn) -> bool:
    """Prove identity pixels for a decoded plain RGB page and native normalizer.

    This is not permission to mutate or close the caller's image. Lazy
    decoders, custom converters, EXIF transforms and transparency are
    deliberately outside the proof.
    """
    return (normalize_rgb_fn is normalize_page_rgb
            and type(image) is Image.Image and image.mode == "RGB"
            and getattr(image, "_im", None) is not None
            and image.width > 0 and image.height > 0
            and "transparency" not in image.info
            and image.getexif().get(ExifTags.Base.Orientation, 1) == 1)


def normalized_rgb_array_snapshot(image, normalize_rgb_fn=normalize_page_rgb, *, np_module=np):
    """A detached numeric snapshot without an intermediate RGB pixel copy.

    Pillow's plain Image array protocol produces packed, independent bytes.
    Injected NumPy/converter implementations retain the historical route.
    """
    if np_module is np and is_plain_normalized_rgb(image, normalize_rgb_fn):
        return np.asarray(image)
    normalized = normalize_rgb_fn(image)
    try:
        return np_module.asarray(normalized)
    finally:
        if normalized is not image and type(normalized) is Image.Image:
            normalized.close()


def _normalize_owned_opaque_indexed_png(opened: Image.Image) -> Image.Image | None:
    """Convert an exclusively owned opaque indexed PNG without cloning its index plane."""
    if opened.mode != "P" or getattr(opened, "format", None) != "PNG":
        return None
    from PIL.PngImagePlugin import PngImageFile

    if type(opened) is not PngImageFile or getattr(opened, "n_frames", 1) != 1:
        return None
    opened.load()
    if (opened.mode != "P" or opened.palette is None or opened.palette.mode != "RGB"
            or "transparency" in opened.info
            or opened.getexif().get(ExifTags.Base.Orientation, 1) != 1):
        return None
    # The owned decoder is retired by the adapter. RGB conversion detaches
    # pixels and copies metadata; the canonical unrotated path otherwise
    # copies the whole index plane before this conversion.
    # The palette is much smaller than the expanded RGB page. Prove
    # grayscale before conversion so startup/display need not scan the
    # full RGB histogram again. This is an optional proof, not a filter.
    gray = False
    try:
        gray = _indexed_palette_proves_gray(opened, opened.getpalette("RGB"))
    except (OSError, ValueError, MemoryError, TypeError):
        pass
    result = opened.convert("RGB")
    opened._pc_owned_indexed_gray = gray
    return result


def normalize_owned_decoder_rgb(opened: Image.Image, normalize_rgb_fn=normalize_page_rgb) -> Image.Image:
    """Normalize an exclusively owned file decoder and release its pixels.

    Pillow's context manager closes the backing stream, not the ImagingCore.
    Call this only for a newly opened decoder, never for a live page. Preserve
    an injected normalizer's ownership transfer if it returns the input.
    """
    normalized = None
    try:
        if normalize_rgb_fn is normalize_page_rgb:
            normalized = _transfer_owned_opaque_rgb(opened)
            if normalized is None and opened.mode == "P":
                opened._pc_owned_indexed_gray = False
                normalized = _normalize_binary_transparent_indexed_png(
                    opened, owned_gray_proof=True,
                )
                if normalized is None:
                    normalized = _normalize_indexed_alpha_table_png(opened, owned_gray_proof=True)
                if normalized is None:
                    normalized = _normalize_owned_opaque_indexed_png(opened)
        if normalized is None:
            normalized = normalize_rgb_fn(opened)
        return normalized
    finally:
        if normalized is not opened and isinstance(opened, Image.Image):
            opened.close()


def _transfer_owned_opaque_rgb(opened: Image.Image) -> Image.Image | None:
    """Move the private core of a decoded opaque, unrotated PNG/JPEG.

    ImageOps.exif_transpose otherwise clones an entire unrotated RGB scan.
    Only these exact built-in, single-frame, loaded non-mapped decoders
    own their pixel core exclusively. The caller immediately closes the
    decoder; the plain Image wrapper retains the independently owned core.
    Never use this for an arbitrary image, injected normalizer, alpha,
    orientation transform, memory map or another decoder plugin.
    """
    return _transfer_owned_opaque_decoder_core(opened, "RGB")


def transfer_owned_gray_decoder_plane(opened: Image.Image) -> Image.Image | None:
    """Retain the private L core of an exclusive, unrotated opaque decoder.

    The caller must retire the decoder after normalizing it. The returned
    plane is independent of the RGB conversion and owns the old pixel core.
    """
    return _transfer_owned_opaque_decoder_core(opened, "L")


def _transfer_owned_opaque_decoder_core(opened: Image.Image, mode: str) -> Image.Image | None:
    if getattr(opened, "mode", None) != mode:
        return None
    if getattr(opened, "format", None) == "PNG":
        from PIL.PngImagePlugin import PngImageFile
        decoder_type = PngImageFile
    elif getattr(opened, "format", None) == "JPEG":
        from PIL.JpegImagePlugin import JpegImageFile
        decoder_type = JpegImageFile
    else:
        return None
    if type(opened) is not decoder_type:
        return None
    opened.load()
    if (opened.mode != mode or "transparency" in opened.info
            or opened.getexif().get(ExifTags.Base.Orientation, 1) != 1
            or getattr(opened, "map", None) is not None or opened.readonly
            or getattr(opened, "n_frames", 1) != 1):
        return None
    # Pillow's own Image.copy uses _new(core.copy()). The decoder is
    # private and about to be retired, so transfer the same core and
    # copied metadata instead. Keep the ordinary canonical path if this
    # optional Pillow construction seam is unavailable.
    try:
        return Image.Image._new(opened, opened.im)
    except (AttributeError, TypeError):
        return None


def decoder_has_normalized_gray_pixels(opened: Image.Image, normalize_rgb_fn) -> bool:
    """Whether the canonical decoder normalization guarantees equal RGB bands.

    Call after normalization: lazy decoders can change mode during load.
    The decoded mode remains available after releasing the owned decoder.
    Never infer monochrome pixels from RGB extrema or an injected converter.
    """
    return (normalize_rgb_fn is normalize_page_rgb and isinstance(opened, Image.Image)
            and (opened.mode in {"1", "L", "LA"}
                 or (opened.mode == "P" and getattr(opened, "_pc_owned_indexed_gray", False) is True)))


def _iter_box_sums(
    mask: np.ndarray,
    radii: tuple[tuple[int, int], ...],
    *,
    compact: bool = False,
) -> Iterator[np.ndarray]:
    """Yield independent sums; opt-in compact counts for bounded boolean windows."""
    if not radii:
        return

    normalized = tuple(
        (max(0, int(radius_y)), max(0, int(radius_x)))
        for radius_y, radius_x in radii
    )
    # Boolean masks already have exactly the required 0/1 values.
    # Copy directly into the int32 integral rather than allocating uint8.
    if isinstance(mask, np.ndarray) and mask.dtype in (np.dtype(bool), np.dtype(np.uint8)):
        source = np.asarray(mask)
    else:
        source = np.asarray(mask, dtype=np.uint8)
    height, width = source.shape
    # A window cannot reach more than the entire image. Bound zero padding
    # even when the requested radius is far larger than a small crop.
    max_ry = max(ry for ry, _ in normalized)
    max_rx = max(rx for _, rx in normalized)
    if max_ry >= height or max_rx >= width:
        max_ry = min(max_ry, max(0, height - 1))
        max_rx = min(max_rx, max(0, width - 1))
        normalized = tuple((min(ry, max_ry), min(rx, max_rx)) for ry, rx in normalized)

    # Inclusion-exclusion is valid modulo 65536 even when the whole-page
    # prefix wraps. For boolean windows with at most 65535 pixels, the final
    # local count is exact in uint16. The default still returns int32.
    dtype = (np.uint16 if compact and source.dtype == np.bool_
             and all((2 * ry + 1) * (2 * rx + 1) <= 65535 for ry, rx in normalized)
             else np.int32)

    # Build the padded integral image in one allocation. The historical
    # version allocated one full-page array per cumulative-sum pass and copied
    # again to add the leading zero border. In-place accumulation preserves the
    # exact integer integral while reducing full-page memory churn.
    integral = np.zeros(
        (height + 2 * max_ry + 1, width + 2 * max_rx + 1),
        dtype=dtype,
    )
    integral[
        1 + max_ry:1 + max_ry + height,
        1 + max_rx:1 + max_rx + width,
    ] = source
    np.cumsum(integral, axis=0, dtype=dtype, out=integral)
    np.cumsum(integral, axis=1, dtype=dtype, out=integral)

    del source
    for radius_y, radius_x in normalized:
        top = max_ry - radius_y
        bottom = max_ry + radius_y + 1
        left = max_rx - radius_x
        right = max_rx + radius_x + 1
        total = (
            integral[bottom:bottom + height, right:right + width]
            - integral[top:top + height, right:right + width]
        )
        total -= integral[bottom:bottom + height, left:left + width]
        total += integral[top:top + height, left:left + width]
        yield total
        del total


def _box_sum(mask: np.ndarray, radius_y: int, radius_x: int) -> np.ndarray:
    """Backward-compatible single window, using the shared integral owner."""
    return next(_iter_box_sums(mask, ((radius_y, radius_x),)))


def _generic_analysis_ink(
    gray_image: Image.Image,
    gray: np.ndarray | None = None,
) -> np.ndarray:
    """Return a conservative local-contrast ink mask for shared preprocessing."""
    gray_u8 = (
        np.asarray(gray_image, dtype=np.uint8)
        if gray is None
        else np.asarray(gray, dtype=np.uint8)
    )
    local_u8 = np.array(
        gray_image.filter(ImageFilter.BoxBlur(5)),
        dtype=np.uint8,
    )
    # gray <= 150 or (gray <= 205 and gray + 20 <= local)
    # is exactly gray <= clamp(local - 20, 150, 205).
    # Clamp before subtraction to avoid uint8 underflow. Reuse the private
    # blurred buffer instead of creating several full-page boolean arrays.
    np.clip(local_u8, 170, 225, out=local_u8)
    local_u8 -= 20
    return gray_u8 <= local_u8


