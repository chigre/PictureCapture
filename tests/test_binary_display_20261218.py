"""Single-channel binary display resize must match historical RGB pixels."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageOps

from picture_capture.ui import main_display_cache as display
from picture_capture.ui import overlay_layout_helpers as overlay


def render(image, size, *, binary=overlay.binary_preview_image, theme=lambda im, mode: im, photo=lambda im: im.copy()):
    app = SimpleNamespace(image=image, photo=None, _display_photo_cache_key=None,
                          binary_preview_var=SimpleNamespace(get=lambda: True), appearance_mode="dark")
    deps = dict(Image=Image, ImageTk=SimpleNamespace(PhotoImage=photo),
                binary_preview_image=binary, themed_display_image=theme)
    return app, deps, display._get_cached_display_photo(app, size, deps=deps)


@pytest.mark.parametrize('kind', ['random', 'white', 'black', 'stripes'])
@pytest.mark.parametrize('size', [(1, 1), (23, 39), (78, 61), (113, 97), (160, 130)])
def test_resized_binary_display_matches_rgb_reference(kind, size):
    rng = np.random.default_rng(541)
    data = rng.integers(0, 256, (61, 78, 3), dtype=np.uint8)
    if kind == 'white':
        data[:] = 255
    elif kind == 'black':
        data[:] = 0
    elif kind == 'stripes':
        data[::2] = 0
        data[1::2] = 255
    with Image.fromarray(data) as image:
        before = image.tobytes()
        with overlay.binary_preview_image(image) as binary:
            with binary.resize(size, Image.Resampling.LANCZOS) as expected:
                app, deps, result = render(image, size)
                try:
                    assert result.mode == 'RGB' and result.size == size
                    assert result.tobytes() == expected.tobytes()
                    assert display._get_cached_display_photo(app, size, deps=deps) is result
                    assert image.tobytes() == before
                finally:
                    result.close()


@pytest.mark.parametrize('mode', ['L', 'RGBA', 'P', '1'])
def test_other_source_modes_keep_original_rgb_resize(mode):
    with Image.new('RGB', (37, 19), 'white') as base:
        base.putpixel((4, 7), (0, 0, 0))
        with base.convert(mode) as source:
            with overlay.binary_preview_image(source) as binary:
                with binary.resize((13, 11), Image.Resampling.LANCZOS) as expected:
                    _, _, actual = render(source, (13, 11))
                    try:
                        assert actual.tobytes() == expected.tobytes()
                    finally:
                        actual.close()


def test_native_resize_only_one_channel_and_closes_mask(monkeypatch):
    calls, outputs = [], []
    resize = Image.Image.resize
    def observe(image, *args, **kwargs):
        calls.append(image)
        result = resize(image, *args, **kwargs)
        outputs.append(result)
        return result
    monkeypatch.setattr(Image.Image, 'resize', observe)
    with Image.new('RGB', (300, 400), 'white') as source:
        _, _, photo = render(source, (100, 120))
        photo.close()
        assert len(calls) == 1 and calls[0].mode == 'L'
        for temporary in calls + outputs:
            with pytest.raises(ValueError):
                temporary.getpixel((0, 0))
        assert source.getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.parametrize('failure', [False, True])
def test_injected_preview_and_theme_keep_rgb_contract(failure):
    owned = []
    def binary(image):
        result = image.copy()
        owned.append(result)
        return result
    def theme(image, mode):
        assert image.mode == 'RGB' and mode == 'dark'
        owned.append(image)
        result = ImageOps.invert(image)
        owned.append(result)
        return result
    def photo(image):
        assert image.getpixel((0, 0)) == (0, 0, 0)
        if failure:
            raise RuntimeError('photo failed')
        return object()
    with Image.new('RGB', (30, 40), 'white') as source:
        if failure:
            with pytest.raises(RuntimeError, match='photo failed'):
                render(source, (15, 20), binary=binary, theme=theme, photo=photo)
        else:
            render(source, (15, 20), binary=binary, theme=theme, photo=photo)
        assert len(owned) == 3
        for temporary in owned:
            with pytest.raises(ValueError):
                temporary.getpixel((0, 0))
        assert source.getpixel((0, 0)) == (255, 255, 255)


def test_public_binary_preview_closes_grayscale_on_histogram_failure(monkeypatch):
    gray = Image.new('L', (10, 20))
    monkeypatch.setattr(ImageOps, 'grayscale', lambda source: gray)
    def fail():
        raise RuntimeError('histogram failed')
    monkeypatch.setattr(gray, 'histogram', fail)
    with Image.new('RGB', (10, 20)) as source:
        with pytest.raises(RuntimeError, match='histogram failed'):
            overlay.binary_preview_image(source)
        with pytest.raises(ValueError):
            gray.getpixel((0, 0))
        assert source.size == (10, 20)
