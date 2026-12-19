"""Bound native OCR histogram scratch space and preserve adaptive ink pixels."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageFilter

from picture_capture.ocr import band_preprocessing as band
from picture_capture.preprocess import core_analysis_pixels as core


@pytest.mark.parametrize("size", [0, 1, 262143, 262144, 262145, 524289, 1000003])
@pytest.mark.parametrize("kind", ["random", "constant", "bimodal"])
def test_native_otsu_matches_unchunked_histogram(size, kind):
    if kind == "random":
        gray = np.random.default_rng(541).integers(0, 256, size, dtype=np.uint8)
    elif kind == "constant":
        gray = np.full(size, 173, dtype=np.uint8)
    else:
        gray = np.resize(np.array([0, 32, 235, 255], dtype=np.uint8), size)
    before = gray.copy()
    # The injected module deliberately uses the unchanged historical path.
    backend = SimpleNamespace(uint8=np.uint8, float64=np.float64,
                              bincount=np.bincount, dot=np.dot, arange=np.arange)
    assert band.otsu_threshold(gray) == band.otsu_threshold(gray, np_module=backend)
    np.testing.assert_array_equal(gray, before)


@pytest.mark.parametrize("dtype", [np.uint8, np.int16, np.float32])
def test_noncontiguous_otsu_preserves_legacy_uint8_cast(dtype):
    gray = np.random.default_rng(19).integers(-300, 500, (701, 801)).astype(dtype)[:, ::-1]
    backend = SimpleNamespace(uint8=np.uint8, float64=np.float64,
                              bincount=np.bincount, dot=np.dot, arange=np.arange)
    assert band.otsu_threshold(gray) == band.otsu_threshold(gray, np_module=backend)


def test_large_native_histogram_bounds_each_bincount(monkeypatch):
    calls = []
    original = np.bincount

    def observe(values, *args, **kwargs):
        calls.append(values.size)
        return original(values, *args, **kwargs)

    monkeypatch.setattr(np, "bincount", observe)
    gray = np.arange(1048579, dtype=np.int32).astype(np.uint8)
    assert 80 <= band.otsu_threshold(gray) <= 220
    assert sum(calls) == gray.size
    assert max(calls) <= 262144


def test_adaptive_native_uint8_all_pixel_pairs_and_offsets(monkeypatch):
    gray = np.broadcast_to(np.arange(256, dtype=np.uint8)[:, None], (256, 256))
    local = np.broadcast_to(np.arange(256, dtype=np.uint8)[None, :], (256, 256))
    signed_gray, signed_local = gray.astype(np.int16), local.astype(np.int16)
    with Image.fromarray(gray) as image, Image.fromarray(local) as blurred:
        monkeypatch.setattr(image, "filter", lambda _: blurred)
        for offset in range(256):
            np.testing.assert_array_equal(core.adaptive_dark_mask(image, 5, offset),
                                          signed_gray < (signed_local - offset))
        np.testing.assert_array_equal(np.asarray(image), gray)
        np.testing.assert_array_equal(np.asarray(blurred), local)


@pytest.mark.parametrize("offset", [-100, 0, 10, 254, 255, 256, 32767, np.int64(5)])
@pytest.mark.parametrize("block", [1, 4, 31])
def test_adaptive_native_matches_signed_reference(offset, block):
    rng = np.random.default_rng(541)
    with Image.fromarray(rng.integers(0, 256, (73, 89), dtype=np.uint8)) as image:
        size = max(3, block)
        if size % 2 == 0:
            size += 1
        with image.filter(ImageFilter.BoxBlur(size // 2)) as blurred:
            expected = np.asarray(image, dtype=np.int16) < (np.asarray(blurred, dtype=np.int16) - max(0, int(offset)))
        np.testing.assert_array_equal(core.adaptive_dark_mask(image, block, offset), expected)


def test_native_adaptive_avoids_full_page_int16_conversion(monkeypatch):
    original = np.asarray
    types = []

    def observe(value, *args, **kwargs):
        if isinstance(value, Image.Image):
            types.append(kwargs.get("dtype"))
        return original(value, *args, **kwargs)

    with Image.new("L", (256, 256), 180) as image:
        monkeypatch.setattr(np, "asarray", observe)
        assert not core.adaptive_dark_mask(image, 31, 10).any()
    assert np.int16 not in types
