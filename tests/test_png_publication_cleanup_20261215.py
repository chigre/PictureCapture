"""Keep private PNG staging cleanup from masking publication outcomes."""
import os
from pathlib import Path

import pytest
from PIL import Image

from picture_capture.thumbnail import cache as thumbnail
from picture_capture.crop import export_output as crop


@pytest.mark.parametrize("kind", ["thumbnail", "crop"])
@pytest.mark.parametrize("failure", ["none", "save", "replace", "interrupt"])
def test_png_publication_cleanup_preserves_outcome(tmp_path, monkeypatch, kind, failure):
    path = tmp_path / "output.png"
    with Image.new("RGB", (4, 3), "red") as initial:
        initial.save(path)
    original = path.read_bytes()
    original_unlink = Path.unlink
    cleanup_calls = []
    primary = KeyboardInterrupt("interrupted") if failure == "interrupt" else OSError("primary write failure")

    def denied_unlink(self, *args, **kwargs):
        if self.name.startswith(".thumbnail-") or self.name.endswith(".tmp.png"):
            cleanup_calls.append(self)
            raise PermissionError("cleanup denied")
        return original_unlink(self, *args, **kwargs)

    def fail(*args, **kwargs):
        raise primary

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", denied_unlink)
        if failure in ("save", "interrupt"):
            patch.setattr(Image.Image, "save", fail)
        elif failure == "replace":
            patch.setattr(os, "replace", fail)

        def publish():
            if kind == "thumbnail":
                with Image.new("RGB", (8, 3), "blue") as image:
                    return thumbnail._publish_cache(image, path, "signature")
            return crop._pad_png(path, 8, transparent=False)

        if failure == "none":
            result = publish()
            assert result == (None if kind == "thumbnail" else (True, 8))
            assert not cleanup_calls
        else:
            with pytest.raises(type(primary)) as caught:
                publish()
            assert caught.value is primary
            assert len(cleanup_calls) == 1
            assert path.read_bytes() == original
    if failure == "none":
        with Image.open(path) as result:
            assert result.size == (8, 3)
            assert result.getpixel((0, 0)) == ((0, 0, 255) if kind == "thumbnail" else (255, 0, 0))
            if kind == "crop":
                assert result.getpixel((7, 0)) == (255, 255, 255)
            else:
                assert result.info[thumbnail.FINGERPRINT_KEY] == "signature"
