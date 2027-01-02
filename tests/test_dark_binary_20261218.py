"""Canonical binary display uses the zero-saturation theme without HSV work."""
from contextlib import closing
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.ui import appearance, main_display_cache as display, overlay_layout_helpers as overlay


def state(source, mode="dark"):
    return SimpleNamespace(image=source, photo=None, _display_photo_cache_key=None,
                           binary_preview_var=SimpleNamespace(get=lambda: True), appearance_mode=mode)


def collaborators(*, binary=overlay.binary_preview_image, theme=appearance.themed_display_image,
                  photo=lambda im: im.copy()):
    return dict(Image=Image, ImageTk=SimpleNamespace(PhotoImage=photo),
                binary_preview_image=binary, themed_display_image=theme)


@pytest.mark.parametrize("size", [(1, 1), (43, 31), (79, 63), (126, 100)])
@pytest.mark.parametrize("kind", ["random", "white", "black", "stripes"])
def test_canonical_dark_binary_matches_historical_rgb_theme(size, kind):
    pixels = np.random.default_rng(541).integers(0, 256, (63, 79, 3), dtype=np.uint8)
    if kind == "white":
        pixels[:] = 255
    elif kind == "black":
        pixels[:] = 0
    elif kind == "stripes":
        pixels[::2] = 0
        pixels[1::2] = 255
    with closing(Image.fromarray(pixels)) as source:
        source.info["dpi"] = (300, 300)
        original = source.tobytes()
        with closing(overlay.binary_preview_image(source)) as binary:
            with closing(binary.resize(size, Image.Resampling.LANCZOS)) as resized:
                with closing(appearance.themed_display_image(resized, "dark")) as expected:
                    app, deps = state(source), collaborators()
                    with closing(display._get_cached_display_photo(app, size, deps=deps)) as actual:
                        assert actual.mode == expected.mode == "RGB"
                        assert actual.size == expected.size == size
                        assert actual.tobytes() == expected.tobytes()
                        assert display._get_cached_display_photo(app, size, deps=deps) is actual
        assert source.tobytes() == original and source.info["dpi"] == (300, 300)


@pytest.mark.parametrize("size", [(40, 30), (80, 60)])
def test_dark_binary_never_builds_hsv_and_releases_owned_images(monkeypatch, size):
    source = Image.new("RGB", (80, 60), "white")
    convert, point, resize = Image.Image.convert, Image.Image.point, Image.Image.resize
    owned, conversions = [], []
    def track(fn):
        def call(image, *args, **kw):
            result = fn(image, *args, **kw)
            if result is not source:
                owned.append(result)
            return result
        return call
    def observed_convert(image, mode=None, *args, **kw):
        conversions.append(mode)
        return track(convert)(image, mode, *args, **kw)
    monkeypatch.setattr(Image.Image, "convert", observed_convert)
    monkeypatch.setattr(Image.Image, "point", track(point))
    monkeypatch.setattr(Image.Image, "resize", track(resize))
    try:
        result = display._get_cached_display_photo(state(source), size, deps=collaborators(photo=lambda im: object()))
        assert result is not None and owned
        assert "HSV" not in conversions
        for temporary in owned:
            with pytest.raises(ValueError):
                temporary.getpixel((0, 0))
        assert source.getpixel((0, 0)) == (255, 255, 255)
    finally:
        source.close()


@pytest.mark.parametrize("kind", ["light", "custom-theme", "custom-binary", "alpha", "transparency"])
def test_dark_shortcut_preserves_existing_fallbacks(monkeypatch, kind):
    calls = []
    source = Image.new("RGBA" if kind == "alpha" else "RGB", (80, 60), "white")
    if kind == "transparency":
        source.info["transparency"] = (0, 0, 0)
    def theme(im, mode):
        calls.append((im.mode, mode))
        return appearance.themed_display_image(im, mode)
    def binary(im):
        calls.append("binary")
        return overlay.binary_preview_image(im)
    # The optimized path is deliberately restricted to the canonical theme and mask.
    deps = collaborators(binary=binary if kind == "custom-binary" else overlay.binary_preview_image,
                         theme=theme if kind == "custom-theme" else appearance.themed_display_image)
    mode = "light" if kind == "light" else "dark"
    with closing(source):
        with closing(overlay.binary_preview_image(source)) as expected_binary:
            with closing(expected_binary.resize((40, 30), Image.Resampling.LANCZOS)) as expected_resize:
                expected = appearance.themed_display_image(expected_resize, mode)
                try:
                    with closing(display._get_cached_display_photo(state(source, mode), (40, 30), deps=deps)) as actual:
                        assert actual.tobytes() == expected.tobytes()
                finally:
                    if expected is not expected_resize:
                        expected.close()
    if kind == "custom-theme":
        assert calls == [("RGB", "dark")]
    elif kind == "custom-binary":
        assert calls == ["binary"]


def test_dark_binary_photo_failure_keeps_cache_and_closes_buffers(monkeypatch):
    owned = []
    convert, point, resize = Image.Image.convert, Image.Image.point, Image.Image.resize
    with closing(Image.new("RGB", (80, 60), "white")) as source:
        def track(fn):
            def call(image, *args, **kw):
                result = fn(image, *args, **kw)
                if result is not source:
                    owned.append(result)
                return result
            return call
        for name, fn in (("convert", convert), ("point", point), ("resize", resize)):
            monkeypatch.setattr(Image.Image, name, track(fn))
        app = state(source)
        previous = app.photo = object()
        app._display_photo_cache_key = ("previous",)
        def fail(im):
            assert im.mode == "RGB"
            raise RuntimeError("photo failed")
        with pytest.raises(RuntimeError, match="photo failed"):
            display._get_cached_display_photo(app, (40, 30), deps=collaborators(photo=fail))
        assert app.photo is previous and app._display_photo_cache_key == ("previous",)
        for temporary in owned:
            with pytest.raises(ValueError):
                temporary.getpixel((0, 0))
        assert source.getpixel((0, 0)) == (255, 255, 255)
