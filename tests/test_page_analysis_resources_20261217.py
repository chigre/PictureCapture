"""Exact integral sums and analysis-image ownership under success and failure."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageOps

from picture_capture.preprocess import analysis_image as analysis
from picture_capture.preprocess import page_pixels as pixels
from picture_capture.preprocess import adaptive_denoise as denoise


@pytest.mark.parametrize("shape", [(0, 7), (7, 0), (1, 1), (1, 7), (7, 1), (31, 27)])
@pytest.mark.parametrize("dtype", [bool, np.uint8, np.int16, np.float64])
def test_integral_matches_independent_padded_reference(shape, dtype):
    mask = np.random.default_rng(541).integers(-300, 300, shape).astype(dtype)[:, ::-1]
    before = mask.copy()
    radii = ((0, 0), (2, 3), (40, 50), (-4, 2), (5, 0))
    results = tuple(pixels._iter_box_sums(mask, radii))
    for (ry, rx), actual in zip(radii, results, strict=True):
        ry, rx = max(0, ry), max(0, rx)
        padded = np.pad(mask.astype(np.uint8), ((ry, ry), (rx, rx)))
        integral = np.pad(padded.cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32), ((1, 0), (1, 0)))
        h, w = 2 * ry + 1, 2 * rx + 1
        expected = integral[h:, w:] - integral[:-h, w:] - integral[h:, :-w] + integral[:-h, :-w]
        np.testing.assert_array_equal(actual, expected)
        assert actual.dtype == np.int32
    np.testing.assert_array_equal(mask, before)


def test_large_radius_does_not_allocate_outside_image_reach(monkeypatch):
    zeros = np.zeros
    allocations = []

    def observe(shape, *args, **kwargs):
        allocations.append(shape)
        assert shape[0] <= 3 * 5 - 1 and shape[1] <= 3 * 7 - 1
        return zeros(shape, *args, **kwargs)

    mask = np.ones((5, 7), dtype=bool)
    monkeypatch.setattr(np, "zeros", observe)
    result = pixels._box_sum(mask, 10000, 20000)
    assert np.all(result == 35) and allocations


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "LA", "P", "1"])
@pytest.mark.parametrize("orientation", [1, 6])
@pytest.mark.parametrize("strength", ["off", "auto"])
def test_supplied_mask_uses_normalized_shape_without_grayscale(monkeypatch, mode, orientation, strength):
    with Image.new("RGB", (81, 63), "white") as base:
        ImageDraw.Draw(base).point((5, 5), fill="black")
        image = base.convert(mode)
    with image:
        image.getexif()[274] = orientation
        before = image.tobytes()
        with pixels.normalize_page_rgb(image) as normalized:
            with ImageOps.grayscale(normalized) as gray:
                ink = pixels._generic_analysis_ink(gray)
            remove, profile = denoise.adaptive_speck_remove_mask(ink, strength=strength)
            expected = np.asarray(normalized).copy()
            expected[remove] = 255
            settings = SimpleNamespace(analysis_denoise_strength=strength)
            original_mask = ink.copy()
            def unexpected(*args):
                pytest.fail("supplied mask must not require grayscale")
            monkeypatch.setattr(analysis.ImageOps, "grayscale", unexpected)
            with analysis.build_analysis_image(image, settings, ink_mask=ink) as result:
                np.testing.assert_array_equal(np.asarray(result), expected)
                assert result.info["analysis_denoise_profile"]["removed_pixels"] == profile.removed_pixels
                assert result.size == normalized.size and result is not image
            assert image.tobytes() == before
            np.testing.assert_array_equal(ink, original_mask)


@pytest.mark.parametrize("fault", ["grayscale", "shape", "denoise", "paste"])
def test_owned_analysis_images_closed_on_failure(monkeypatch, fault):
    with Image.new("RGB", (23, 31), "white") as image:
        image.putpixel((5, 5), (0, 0, 0))
        private = image.copy()
        monkeypatch.setattr(analysis, "normalize_page_rgb", lambda _: private)
        created = []
        copy = Image.Image.copy
        def track_copy(self):
            result = copy(self)
            created.append(result)
            return result
        def fail(*args, **kwargs):
            raise RuntimeError("synthetic analysis failure")
        if fault == "grayscale":
            monkeypatch.setattr(analysis.ImageOps, "grayscale", fail)
        elif fault == "denoise":
            monkeypatch.setattr(analysis, "adaptive_speck_remove_mask", fail)
        elif fault == "paste":
            monkeypatch.setattr(Image.Image, "copy", track_copy)
            monkeypatch.setattr(Image.Image, "paste", fail)
        with pytest.raises(ValueError if fault == "shape" else RuntimeError):
            analysis.build_analysis_image(image, SimpleNamespace(analysis_denoise_strength="auto"),
                                          ink_mask=np.ones((2, 2), bool) if fault == "shape" else None)
        with pytest.raises(ValueError):
            private.getpixel((0, 0))
        if fault == "paste":
            assert created
            for owned in created:
                with pytest.raises(ValueError):
                    owned.getpixel((0, 0))
        assert image.getpixel((5, 5)) == (0, 0, 0)
