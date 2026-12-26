"""Thumbnail single-channel reductions must preserve RGB pixels and ownership."""
from contextlib import closing
import pytest
from PIL import Image, PngImagePlugin

from picture_capture.thumbnail import cache
from picture_capture.preprocess.page_pixels import normalize_owned_decoder_rgb, normalize_page_rgb


def historical(path):
    with Image.open(path) as source:
        source.draft("RGB", cache.CACHE_BOUNDS)
        display = normalize_owned_decoder_rgb(source, normalize_page_rgb)
    display.thumbnail(cache.CACHE_BOUNDS, Image.Resampling.LANCZOS)
    return display


@pytest.mark.parametrize("size", [(1000,1000), (1201,1399), (1600,900), (130,10000), (10000,130)])
def test_large_gray_png_thumb_pixels_match_historical(tmp_path, size):
    path = tmp_path / "页𠯩.png"
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("scan", "gray")
    with closing(Image.effect_noise(size, 35)) as image:
        image.save(path, pnginfo=metadata)
    with closing(historical(path)) as expected, closing(cache._build_thumbnail(path)) as actual:
        assert (actual.mode, actual.size, actual.tobytes(), actual.info) == (
            expected.mode, expected.size, expected.tobytes(), expected.info
        )


@pytest.mark.parametrize("kind", ["small", "transparent", "rotated", "color", "bilevel", "jpeg", "injected"])
def test_gray_thumbnail_fallbacks_preserve_historical(tmp_path, monkeypatch, kind):
    path = tmp_path / ("scan.jpg" if kind == "jpeg" else "scan.png")
    size = (100,150) if kind == "small" else (1100,1000)
    mode = {"color":"RGB", "bilevel":"1"}.get(kind,"L")
    with closing(Image.new(mode, size, 120 if mode != "RGB" else (123,20,99))) as image:
        options = {}
        if kind == "transparent":
            options["transparency"] = 120
        elif kind == "rotated":
            exif = image.getexif()
            exif[274] = 6
            options["exif"] = exif
        image.save(path, **options)
    calls = []
    native = cache.normalize_owned_decoder_rgb
    def normalize(source, converter):
        calls.append(source)
        return native(source, converter)
    monkeypatch.setattr(cache, "normalize_owned_decoder_rgb", normalize)
    if kind == "injected":
        monkeypatch.setattr(cache, "normalize_page_rgb", lambda image: normalize_page_rgb(image))
    with closing(historical(path)) as expected, closing(cache._build_thumbnail(path)) as actual:
        assert (actual.mode, actual.size, actual.tobytes()) == (expected.mode, expected.size, expected.tobytes())
    assert len(calls) == 1


def test_gray_thumbnail_releases_private_pixels_even_on_resize_failure(tmp_path, monkeypatch):
    path = tmp_path / "scan.png"
    with closing(Image.new("L", (1000,1000), 100)) as image:
        image.save(path)
    owned = []
    native = cache._private_gray_thumbnail_input
    def stage(source):
        gray = native(source)
        assert gray is not None
        owned.extend((source,gray))
        def fail(*args):
            with pytest.raises(ValueError):
                source.getpixel((0,0))
            raise OSError("synthetic thumbnail resize failure")
        monkeypatch.setattr(gray, "thumbnail", fail)
        return gray
    monkeypatch.setattr(cache, "_private_gray_thumbnail_input", stage)
    with pytest.raises(OSError, match="synthetic thumbnail"):
        cache._build_thumbnail(path)
    assert len(owned) == 2
    for image in owned:
        with pytest.raises(ValueError):
            image.getpixel((0,0))
