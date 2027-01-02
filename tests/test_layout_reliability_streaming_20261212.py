"""Shared integral windows retain exact layout-speck decisions."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.layout import reliability
from picture_capture.preprocess import adaptive_denoise, page_pixels


def test_single_window_implementations_share_owner():
    assert reliability._box_sum is adaptive_denoise._box_sum is page_pixels._box_sum


@pytest.mark.parametrize("shape", [(1, 1), (1, 29), (29, 1), (67, 53), (160, 220)])
@pytest.mark.parametrize("density", [0, .01, .3, 1])
def test_layout_cleanup_exact_reference_and_input_ownership(shape, density):
    rng = np.random.default_rng(781)
    mask = rng.random(shape) < density
    local5, local11, vertical, horizontal = (
        page_pixels._box_sum(mask, y, x) for y, x in ((2, 2), (5, 5), (6, 0), (0, 6))
    )
    remove = mask & (local5 <= 6) & (local11 <= 10) & (vertical < 6) & (horizontal < 6)
    pixels = rng.integers(0, 256, (*shape, 3), dtype=np.uint8)
    expected = pixels.copy()
    expected[remove] = 255
    source = Image.fromarray(pixels)
    before = source.tobytes()
    backend = SimpleNamespace(_analysis_ink_mask=lambda gray, settings: mask)
    result = reliability.clean_layout_speckles(source, None, backend)
    try:
        np.testing.assert_array_equal(np.asarray(result), expected)
        assert source.tobytes() == before
        assert result is not source
    finally:
        result.close()
        source.close()


def test_layout_cleanup_closes_owned_page_on_backend_failure(monkeypatch):
    source = Image.new("RGB", (40, 50))
    owned = source.copy()
    monkeypatch.setattr(reliability, "normalize_page_rgb", lambda _: owned)
    def fail(*args):
        raise RuntimeError("backend failure")
    try:
        with pytest.raises(RuntimeError, match="backend failure"):
            reliability.clean_layout_speckles(source, None, SimpleNamespace(_analysis_ink_mask=fail))
        with pytest.raises(ValueError):
            owned.getpixel((0, 0))
        assert source.getpixel((0, 0)) == (0, 0, 0)
    finally:
        source.close()
        owned.close()

def test_streamed_windows_share_pixel_owner():
    assert reliability._iter_box_sums is adaptive_denoise._iter_box_sums is page_pixels._iter_box_sums


def test_dense_layout_skips_unused_directional_windows(monkeypatch):
    mask = np.ones((80, 90), dtype=bool)
    called = []
    closed = []
    original = reliability._iter_box_sums

    def observe(ink, radii):
        generator = original(ink, radii)
        try:
            for radius, counts in zip(radii, generator):
                called.append(radius)
                yield counts
        finally:
            generator.close()
            closed.append(True)

    monkeypatch.setattr(reliability, "_iter_box_sums", observe)
    with Image.new("RGB", (90, 80), "black") as source:
        with reliability.clean_layout_speckles(
            source, None, SimpleNamespace(_analysis_ink_mask=lambda gray, settings: mask)
        ) as result:
            assert result.tobytes() == source.tobytes()
            assert result is not source
    assert called == [(2, 2)]
    assert closed == [True]
