"""Invalid disposable previews must not bypass Pillow's pixel safety limits."""
import warnings

import pytest
from PIL import Image, PngImagePlugin

from picture_capture.thumbnail import cache as owner


@pytest.mark.parametrize("size", [(40, 40), (50, 50)])
@pytest.mark.parametrize("legacy", [False, True])
def test_oversized_cache_is_disposable_without_disabling_pixel_guard(tmp_path, monkeypatch, size, legacy):
    source = tmp_path / "scan.png"
    signature = "a" * 64
    cached = owner._legacy_cache_path(tmp_path, source) if legacy else tmp_path / "cache.png"
    cached.parent.mkdir(parents=True, exist_ok=True)
    meta = PngImagePlugin.PngInfo()
    meta.add_text(owner.FINGERPRINT_KEY, signature)
    for key, value in owner._metadata_identity(source).items():
        meta.add_text(key, value)
    with Image.new("RGB", size, "red") as image:
        image.save(cached, pnginfo=meta)
    before = cached.read_bytes()
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with pytest.raises((Image.DecompressionBombError, Image.DecompressionBombWarning)):
            with Image.open(cached):
                pass
        if legacy:
            owner._retire_legacy_cache(tmp_path, source)
        else:
            assert owner._read_valid_thumbnail(cached, signature, owner._metadata_identity(source)) is None
        assert Image.MAX_IMAGE_PIXELS == 1000
    assert cached.read_bytes() == before


def test_small_valid_cache_read_and_legacy_retirement(tmp_path, monkeypatch):
    source = tmp_path / "scan.png"
    cached = owner._legacy_cache_path(tmp_path, source)
    cached.parent.mkdir(parents=True)
    signature = "b" * 64
    meta = PngImagePlugin.PngInfo()
    meta.add_text(owner.FINGERPRINT_KEY, signature)
    for key, value in owner._metadata_identity(source).items():
        meta.add_text(key, value)
    with Image.new("RGB", (16, 20), "blue") as image:
        image.save(cached, pnginfo=meta)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with owner._read_valid_thumbnail(cached, signature, owner._metadata_identity(source)) as image:
        assert image.getpixel((0, 0)) == (0, 0, 255)
    owner._retire_legacy_cache(tmp_path, source)
    assert not cached.exists()
