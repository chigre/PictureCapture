"""Projection scores and source ownership survive the bounded-buffer path."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageOps

from picture_capture.preprocess import content_bounds as bounds


def _reference_skew(image, builder, writing_mode):
    source = bounds.normalize_page_rgb(image)
    scale = min(1.0, 1000.0 / max(1, max(source.size)))
    work = source.resize((max(1, round(source.width * scale)),
                          max(1, round(source.height * scale))), Image.Resampling.BILINEAR) if scale < 1.0 else source
    gray = np.asarray(ImageOps.grayscale(work), dtype=np.uint8)
    mask = Image.fromarray(builder(gray, None).astype(np.uint8) * 255, mode="L")
    axis = 0 if writing_mode.startswith("vertical") else 1

    def score(angle):
        rotated = mask.rotate(angle, resample=Image.Resampling.NEAREST, expand=False, fillcolor=0)
        try:
            projection = (np.asarray(rotated, dtype=np.float32) / 255.0).sum(axis=axis)
            return float(np.square(np.diff(projection)).sum())
        finally:
            rotated.close()

    try:
        coarse = [step * 0.25 for step in range(-10, 11)]
        best = coarse[int(np.argmax([score(angle) for angle in coarse]))]
        fine = [best - 0.25 + step * 0.05 for step in range(11)]
        return float(fine[int(np.argmax([score(angle) for angle in fine]))])
    finally:
        mask.close()
        if work is not source:
            work.close()
        source.close()


@pytest.mark.parametrize("shape", [(31, 47), (320, 240), (1801, 1301), (1000, 1001)])
@pytest.mark.parametrize("writing_mode", ["horizontal-tb", "vertical-rl"])
@pytest.mark.parametrize("kind", ["bool", "uint8", "nonbinary"])
def test_skew_preserves_angle_and_source(shape, writing_mode, kind):
    with Image.new("RGB", shape, "white") as image:
        draw = ImageDraw.Draw(image)
        for y in range(6, shape[1] - 5, 17):
            draw.line((4, y, shape[0] - 5, y + 3), fill="black", width=2)
        before = image.tobytes()

        def builder(gray, _):
            ink = gray < 180
            return ink if kind == "bool" else ink.astype(np.uint8) * (1 if kind == "uint8" else 2)

        expected = _reference_skew(image, builder, writing_mode)
        assert bounds._projection_skew_fallback(image, None, writing_mode=writing_mode,
                                                ink_mask_builder=builder) == expected
        assert image.tobytes() == before


@pytest.mark.parametrize("shape", [(31, 47), (320, 240), (1801, 1301), (2400, 1900)])
@pytest.mark.parametrize("orientation", [1, 6])
def test_projection_gray_matches_historical_pixels(shape, orientation):
    with Image.new("RGB", shape, "white") as image:
        ImageDraw.Draw(image).rectangle((shape[0] // 5, shape[1] // 5,
                                        shape[0] * 4 // 5, shape[1] * 4 // 5), fill="black")
        image.getexif()[274] = orientation
        source = bounds.normalize_page_rgb(image)
        try:
            for limit in (1000.0, 1800.0):
                scale = min(1.0, limit / max(1, max(source.size)))
                work = source.resize((max(1, round(source.width * scale)),
                                      max(1, round(source.height * scale))), Image.Resampling.BILINEAR) if scale < 1.0 else source
                gray_image = ImageOps.grayscale(work)
                try:
                    gray, actual_scale, size = bounds._projection_gray(image, limit)
                    np.testing.assert_array_equal(gray, np.asarray(gray_image, dtype=np.uint8))
                    assert actual_scale == scale and size == source.size
                finally:
                    gray_image.close()
                    if work is not source:
                        work.close()
        finally:
            source.close()


@pytest.mark.parametrize("shape", [(30, 40), (2400, 1900)])
@pytest.mark.parametrize("operation", ["bounds", "skew"])
def test_owned_rgb_released_before_mask_error(monkeypatch, shape, operation):
    with Image.new("RGB", shape, "white") as image:
        private = image.copy()
        monkeypatch.setattr(bounds, "normalize_page_rgb", lambda _: private)

        def builder(gray, _):
            with pytest.raises(ValueError):
                private.getpixel((0, 0))
            assert gray.shape[0] > 0
            raise RuntimeError("injected mask error")

        with pytest.raises(RuntimeError, match="injected mask error"):
            if operation == "bounds":
                bounds._projection_content_box(image, None, ink_mask_builder=builder)
            else:
                bounds._projection_skew_fallback(image, None, writing_mode="vertical-rl", ink_mask_builder=builder)
        assert image.getpixel((0, 0)) == (255, 255, 255)


def test_skew_does_not_repeat_rotations_and_closes_owned_pixels(monkeypatch):
    rotate = Image.Image.rotate
    calls, images = [], []

    def observe(self, angle, *args, **kwargs):
        calls.append(angle)
        result = rotate(self, angle, *args, **kwargs)
        images.append(result)
        return result

    monkeypatch.setattr(Image.Image, "rotate", observe)
    with Image.new("RGB", (100, 120), "white") as image:
        ImageDraw.Draw(image).line((10, 40, 90, 40), fill="black", width=2)
        bounds._projection_skew_fallback(image, None, writing_mode="horizontal-tb",
                                         ink_mask_builder=lambda gray, _: gray < 180)
    assert len(calls) == len(set(calls)) < 32
    for rotated in images:
        with pytest.raises(ValueError):
            rotated.getpixel((0, 0))
