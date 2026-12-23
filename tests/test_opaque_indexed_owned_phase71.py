"""Opaque indexed PNG fast path: exact canonical pixels and ownership."""
from io import BytesIO

import numpy as np
import pytest
from PIL import Image, PngImagePlugin

from picture_capture.preprocess import page_pixels as pixels


def indexed_png(*, bits=8, gray=False, orientation=None, transparency=None):
    rng = np.random.default_rng(71)
    data = rng.integers(0, 2 ** bits, size=(371, 513), dtype=np.uint8)
    with Image.fromarray(data).convert("P") as image:
        image.putpalette([
            c for i in range(256)
            for c in ([i] * 3 if gray else [i, (i * 13) % 256, (i * 31) % 256])
        ])
        exif = Image.Exif()
        exif[315] = "test"
        if orientation is not None:
            exif[274] = orientation
        meta = PngImagePlugin.PngInfo()
        meta.add_text("Comment", "𠯩 test")
        kwargs = dict(bits=bits, exif=exif, pnginfo=meta)
        if transparency is not None:
            kwargs["transparency"] = transparency
        output = BytesIO()
        image.save(output, format="PNG", **kwargs)
        return output.getvalue()


@pytest.mark.parametrize("bits", [1, 2, 4, 8])
@pytest.mark.parametrize("gray", [True, False])
@pytest.mark.parametrize("orientation", [None, 1])
def test_opaque_indexed_owned_path_matches_canonical(bits, gray, orientation):
    raw = indexed_png(bits=bits, gray=gray, orientation=orientation)
    with Image.open(BytesIO(raw)) as source:
        expected = pixels.normalize_page_rgb(source)
    with Image.open(BytesIO(raw)) as decoder:
        result = pixels.normalize_owned_decoder_rgb(decoder)
        # Read the result after the owned decoder has been retired.
        assert result is not decoder
    try:
        assert result.mode == expected.mode == "RGB"
        assert result.size == expected.size
        assert result.tobytes() == expected.tobytes()
        assert result.info == expected.info
        assert dict(result.getexif()) == dict(expected.getexif())
    finally:
        expected.close()
        result.close()


@pytest.mark.parametrize("orientation", [2, 3, 4, 5, 6, 7, 8])
def test_exif_transform_is_not_eligible(orientation):
    with Image.open(BytesIO(indexed_png(orientation=orientation))) as decoder:
        assert pixels._normalize_owned_opaque_indexed_png(decoder) is None


@pytest.mark.parametrize("alpha", [0, bytes([0, 127, 255])])
def test_transparency_retains_canonical_path(alpha):
    raw = indexed_png(transparency=alpha)
    with Image.open(BytesIO(raw)) as decoder:
        assert pixels._normalize_owned_opaque_indexed_png(decoder) is None
        expected = pixels.normalize_page_rgb(decoder)
    with Image.open(BytesIO(raw)) as decoder:
        result = pixels.normalize_owned_decoder_rgb(decoder)
    try:
        assert result.tobytes() == expected.tobytes()
        assert result.info == expected.info
    finally:
        result.close()
        expected.close()


def test_nonfile_image_and_injected_normalizer_remain_outside_fast_path():
    with Image.new("P", (12, 13)) as image:
        assert pixels._normalize_owned_opaque_indexed_png(image) is None
    calls = []
    raw = indexed_png()

    def injected(decoder):
        calls.append(decoder)
        return Image.new("RGB", decoder.size, "red")

    with Image.open(BytesIO(raw)) as decoder:
        result = pixels.normalize_owned_decoder_rgb(decoder, injected)
        assert calls == [decoder]
    try:
        assert result.getpixel((0, 0)) == (255, 0, 0)
    finally:
        result.close()


def test_actual_owned_opaque_path_avoids_public_normalizer(monkeypatch):
    # The default argument retains the native function object. Fail only the
    # historical whole-index-plane copy operation, which would be reached by
    # the public unrotated P-mode normalization.
    raw = indexed_png()
    original = pixels.ImageOps.exif_transpose
    def forbidden(*args, **kwargs):
        pytest.fail("opaque owned PNG reached historical EXIF-copy path")
    monkeypatch.setattr(pixels.ImageOps, "exif_transpose", forbidden)
    with Image.open(BytesIO(raw)) as decoder:
        result = pixels.normalize_owned_decoder_rgb(decoder)
    try:
        assert result.mode == "RGB"
    finally:
        result.close()
    monkeypatch.setattr(pixels.ImageOps, "exif_transpose", original)
