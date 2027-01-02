"""Canonical analysis retains two independent owners and exact source pixels."""
from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from picture_capture.design import page_design as owner
from picture_capture.models import AppSettings


@pytest.mark.parametrize("mode", ["RGB", "L", "RGBA", "P"])
@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_cw90", "rotate_ccw90"])
@pytest.mark.parametrize("masked", [False, True])
def test_private_template_transfer_preserves_canonical_pixels(monkeypatch, mode, transform, masked):
    settings = AppSettings(
        layout_transform=transform,
        profile_header_mode="present" if masked else "none",
        profile_footer_mode="present" if masked else "none",
        profile_side_content_mode="left" if masked else "none",
    )
    with Image.new(mode, (87, 113), 0 if mode == "P" else "white") as image:
        if mode == "P":
            image.putpalette([255, 255, 255, 0, 0, 0])
            image.info["transparency"] = 0
        ImageDraw.Draw(image).rectangle((5, 8, 59, 41), fill=1 if mode == "P" else "black")
        image.info["dpi"] = (300, 300)
        before = (image.mode, image.size, image.tobytes(), dict(image.info))
        with monkeypatch.context() as patch:
            patch.setattr(owner, "_NATIVE_ANALYSIS_TEMPLATE", object())
            old_source, old_canonical, old_transform, old_settings = owner._analysis_page(image, settings, 0)
        source, canonical, actual_transform, actual_settings = owner._analysis_page(image, settings, 0)
        try:
            assert actual_transform == old_transform and actual_settings == old_settings
            assert source is not canonical and source is not image and canonical is not image
            for old, new in [(old_source, source), (old_canonical, canonical)]:
                assert (old.mode, old.size, old.info, old.tobytes()) == (
                    new.mode, new.size, new.info, new.tobytes())
            preserved = source.tobytes()
            canonical.putpixel((0, 0), (1, 2, 3))
            assert source.tobytes() == preserved
            canonical.close()
            assert source.tobytes() == preserved
            assert (image.mode, image.size, image.tobytes(), dict(image.info)) == before
        finally:
            for value in (old_source, old_canonical, source, canonical):
                value.close()


def test_identity_canonicalization_eliminates_one_full_copy(monkeypatch):
    original_copy = Image.Image.copy
    copies = []
    def counted(image):
        copies.append(image.size)
        return original_copy(image)
    monkeypatch.setattr(Image.Image, "copy", counted)
    with Image.new("RGB", (640, 900), "white") as image:
        settings = AppSettings(layout_transform="identity")
        with monkeypatch.context() as patch:
            patch.setattr(owner, "_NATIVE_ANALYSIS_TEMPLATE", object())
            source, canonical, _, _ = owner._analysis_page(image, settings, 0)
            source.close()
            canonical.close()
        baseline = len(copies)
        copies.clear()
        source, canonical, _, _ = owner._analysis_page(image, settings, 0)
        source.close()
        canonical.close()
        assert len(copies) == baseline - 1


def test_custom_canonical_transform_keeps_original_callback(monkeypatch):
    original = owner.LayoutTransform.canonical_image_for_analysis
    seen = []
    def custom(self, image):
        seen.append(self.kind)
        return original(self, image)
    monkeypatch.setattr(owner.LayoutTransform, "canonical_image_for_analysis", custom)
    with Image.new("RGB", (64, 80), "white") as image:
        source, canonical, _, _ = owner._analysis_page(image, AppSettings(), 0)
        source.close()
        canonical.close()
    assert seen == ["identity"]
