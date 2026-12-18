"""Focused row photos release only native private display images."""
from contextlib import closing
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.ui import focused_row_paint as owner


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("placeholder", [False, True])
@pytest.mark.parametrize("failure", [False, True])
def test_native_photo_releases_only_private_pixels(monkeypatch, mode, placeholder, failure):
    with closing(Image.new("RGB", (16, 8), "white")) as borrowed:
        source, rendered = [], []
        native_theme = owner._native_themed_display_image

        def theme(crop, mode):
            source.append(crop)
            result = native_theme(crop, mode)
            rendered.append(result)
            return result

        def photo(image):
            expected = image.tobytes()
            if failure:
                raise RuntimeError("synthetic Tk failure")
            return expected

        monkeypatch.setattr(owner, "_native_themed_display_image", theme)
        monkeypatch.setattr(owner, "_NATIVE_PHOTO", photo)
        deps = NS(Image=Image, ImageTk=NS(PhotoImage=photo), themed_display_image=theme)
        crops = [] if placeholder else [borrowed]
        if failure:
            with pytest.raises(RuntimeError, match="synthetic Tk failure"):
                owner.focused_row_photo(deps, crops, 0, mode)
        else:
            assert owner.focused_row_photo(deps, crops, 0, mode)
        assert borrowed.getpixel((0, 0)) == (255, 255, 255)
        if placeholder:
            with pytest.raises(ValueError, match="closed"):
                source[0].getpixel((0, 0))
        if rendered[0] is not source[0]:
            with pytest.raises(ValueError, match="closed"):
                rendered[0].getpixel((0, 0))


@pytest.mark.parametrize("adapter", ["theme", "photo"])
def test_alternate_photo_or_theme_can_retain_pixels(monkeypatch, adapter):
    with closing(Image.new("RGB", (4, 4), "white")) as crop:
        with closing(Image.new("RGB", (4, 4), "red")) as shared:
            theme = lambda *_: shared
            photo = lambda image: image
            if adapter == "theme":
                monkeypatch.setattr(owner, "_NATIVE_PHOTO", photo)
            else:
                monkeypatch.setattr(owner, "_native_themed_display_image", theme)
            deps = NS(Image=Image, ImageTk=NS(PhotoImage=photo), themed_display_image=theme)
            assert owner.focused_row_photo(deps, [crop], 0, "dark") is shared
            assert shared.getpixel((0, 0)) == (255, 0, 0)
            assert crop.getpixel((0, 0)) == (255, 255, 255)
