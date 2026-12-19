"""Exact preprocessing buffer parity, including non-contiguous and unusual inputs."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageFilter

from picture_capture.preprocess import core_analysis_pixels as core
from picture_capture.preprocess import page_pixels as pixels


@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "CMYK"])
@pytest.mark.parametrize("supplied", [False, True])
def test_ink_buffer_matches_historical_predicate(mode, supplied):
    rng = np.random.default_rng(541)
    with Image.fromarray(rng.integers(0, 256, (37, 41, 3), dtype=np.uint8)) as source:
        with source.convert(mode) as image:
            before = image.tobytes()
            gray = np.asarray(image, dtype=np.uint8)
            if supplied:
                gray = gray[:, ::-1]
            signed = gray.astype(np.int16)
            with image.filter(ImageFilter.BoxBlur(5)) as blurred:
                local = np.asarray(blurred, dtype=np.int16)
            expected = (signed <= 150) | ((signed <= 205) & (signed + 20 <= local))
            np.testing.assert_array_equal(
                pixels._generic_analysis_ink(image, gray if supplied else None), expected,
            )
            assert image.tobytes() == before


@pytest.mark.parametrize("size", [1, 3, 10, 255])
@pytest.mark.parametrize("offset", [-5, 0, 10, 255, 32767, 32768])
def test_adaptive_threshold_preserves_scalar_semantics(size, offset):
    data = np.random.default_rng(19).integers(0, 256, (21, 25), dtype=np.uint8)
    with Image.fromarray(data) as image:
        before = image.tobytes()
        block = max(3, size)
        if block % 2 == 0:
            block += 1
        gray = np.asarray(image, dtype=np.int16)
        with image.filter(ImageFilter.BoxBlur(max(1, block // 2))) as blurred:
            local = np.asarray(blurred, dtype=np.int16)
        try:
            expected = gray < (local - max(0, offset))
        except Exception as exc:
            with pytest.raises(type(exc)):
                core.adaptive_dark_mask(image, size, offset)
        else:
            np.testing.assert_array_equal(core.adaptive_dark_mask(image, size, offset), expected)
        assert image.tobytes() == before


@pytest.mark.parametrize("dtype", [bool, np.uint8, np.int16, np.int64, np.float64])
@pytest.mark.parametrize("shape", [(0, 7), (1, 1), (31, 27)])
def test_integral_direct_mask_copy_preserves_uint8_conversion(dtype, shape):
    mask = np.random.default_rng(2).integers(-300, 300, shape).astype(dtype)[:, ::-1]
    before = mask.copy()
    radii = ((0, 0), (2, 3), (5, 5), (6, 0), (0, 6))
    actual = tuple(pixels._iter_box_sums(mask, radii))
    for (ry, rx), window in zip(radii, actual, strict=True):
        padded = np.pad(np.asarray(mask, dtype=np.uint8), ((ry, ry), (rx, rx)))
        integral = np.pad(
            padded.cumsum(axis=0, dtype=np.int32).cumsum(axis=1, dtype=np.int32),
            ((1, 0), (1, 0)),
        )
        h, w = 2 * ry + 1, 2 * rx + 1
        expected = integral[h:, w:] - integral[:-h, w:] - integral[h:, :-w] + integral[:-h, :-w]
        np.testing.assert_array_equal(window, expected)
        assert window.dtype == np.int32
    np.testing.assert_array_equal(mask, before)


def test_ink_threshold_equivalence_for_all_uint8_pairs(monkeypatch):
    gray = np.broadcast_to(np.arange(256, dtype=np.uint8)[:, None], (256, 256))
    local = np.broadcast_to(np.arange(256, dtype=np.uint8)[None, :], (256, 256))
    signed = gray.astype(np.int16)
    expected = (signed <= 150) | ((signed <= 205) & (signed + 20 <= local.astype(np.int16)))
    with Image.fromarray(local) as blurred, Image.new("L", (256, 256)) as image:
        monkeypatch.setattr(image, "filter", lambda _filter: blurred)
        np.testing.assert_array_equal(pixels._generic_analysis_ink(image, gray), expected)
        np.testing.assert_array_equal(np.asarray(blurred), local)


def test_adaptive_injected_readonly_backend_preserves_input():
    array = np.arange(100, dtype=np.int16).reshape(10, 10)
    array.flags.writeable = False
    backend = SimpleNamespace(asarray=lambda *_a, **_kw: array, int16=np.int16)
    before = array.copy()
    with Image.new("L", (10, 10)) as image:
        np.testing.assert_array_equal(
            core.adaptive_dark_mask(image, 5, 3, np_module=backend),
            array < (array - 3),
        )
    np.testing.assert_array_equal(array, before)
    assert not array.flags.writeable
