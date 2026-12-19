"""Geometry-only display crops need not clone an unmasked source page."""
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture import app
from picture_capture.models import AppSettings
from picture_capture.profile import semantics


def _display_owner(image, settings, page_index):
    owner = SimpleNamespace(
        image=image, settings=settings, current_index=page_index,
        _display_geometry_cache=None, _display_geometry_cache_key=None,
    )
    owner._display_geometry_key = lambda: app.PictureCaptureApp._display_geometry_key(owner)
    owner._current_effective_profile_settings = lambda: app.PictureCaptureApp._current_effective_profile_settings(owner)
    return owner


@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
def test_unmasked_main_and_review_geometry_do_not_clone_full_source(monkeypatch, transform):
    settings = AppSettings(layout_transform=transform, follow_column_deformation=False,
                           profile_header_mode="auto", profile_footer_mode="none",
                           profile_side_content_mode="none", columns=2)
    with Image.new("RGB", (320, 440), (31, 64, 95)) as source:
        source.putpixel((4, 7), (255, 80, 11))
        expected_settings = semantics.effective_page_settings(settings, source.size, 1)
        with semantics.page_template_analysis_image(source, expected_settings, 1) as analysis:
            expected = app.derive_geometry(analysis, expected_settings)
        pixels = source.tobytes()
        original_copy = Image.Image.copy
        copied_source = []

        def copy(image):
            if image is source:
                copied_source.append(image)
            return original_copy(image)

        monkeypatch.setattr(Image.Image, "copy", copy)
        owner = _display_owner(source, settings, 1)
        main = app.PictureCaptureApp._get_cached_display_geometry(owner)
        review_settings, review = app._review_crop_context(source, settings, 500, 1)
        assert main == expected and review == expected
        assert source.tobytes() == pixels
        assert review_settings == expected_settings
        # Unmasked plain RGB source can be read, not copied, for geometry.
        assert copied_source == []


def test_masked_or_injected_geometry_retains_disposable_analysis(monkeypatch):
    with Image.new("RGB", (100, 160), "black") as source:
        settings = AppSettings(profile_header_mode="present", profile_header_percent=20,
                               profile_side_content_mode="outer", profile_page_pair_mode="alternate")
        captured = []

        def geometry(image, settings):
            captured.append(image)
            assert image is not source
            assert image.getpixel((10, 5)) == (255, 255, 255)
            return object()

        monkeypatch.setattr(app, "derive_geometry", geometry)
        app._review_crop_context(source, settings, 500, 1)
        assert source.getpixel((10, 5)) == (0, 0, 0)
        with pytest.raises(ValueError, match="closed image"):
            captured[0].getpixel((10, 5))
        settings.profile_header_mode = "auto"
        settings.profile_side_content_mode = "none"

        def unmasked_geometry(image, settings):
            assert image is not source
            assert image.getpixel((10, 5)) == (0, 0, 0)
            return object()

        monkeypatch.setattr(app, "derive_geometry", unmasked_geometry)
        app._review_crop_context(source, settings, 500, 1)


@pytest.mark.parametrize("mask", [False, True])
@pytest.mark.parametrize("page_index", [0, 1])
def test_deformation_geometry_equals_masked_reference(mask, page_index):
    settings = AppSettings(
        follow_column_deformation=True, columns=2,
        profile_header_mode="present" if mask else "auto",
        profile_footer_mode="present" if mask else "auto",
        profile_side_content_mode="outer" if mask else "none",
        profile_page_pair_mode="alternate",
        profile_side_percent_a=5, profile_side_percent_b=17,
        manual_x=15, column_width=80, character_height=16,
    )
    from PIL import ImageDraw
    with Image.new("RGB", (215, 300), "white") as source:
        draw = ImageDraw.Draw(source)
        for y in range(40, 250, 15):
            draw.rectangle((25 + y % 3, y, 90, y+4), fill="black")
            draw.rectangle((118, y, 192, y+4), fill="black")
        del draw
        before = source.tobytes()
        effective = semantics.effective_page_settings(settings, source.size, page_index)
        with semantics.page_template_analysis_image(source, effective, page_index) as copy:
            expected = app.derive_geometry(copy, effective)
        geometry = app.PictureCaptureApp._get_cached_display_geometry(
            _display_owner(source, settings, page_index))
        review_settings, review = app._review_crop_context(source, settings, 500, page_index)
        assert geometry == expected == review
        assert review_settings == effective
        assert source.tobytes() == before


@pytest.mark.parametrize("kind", ["RGBA", "transparency", "exif", "lazy"])
def test_geometry_borrow_preserves_original_copy_contract_for_other_inputs(tmp_path, kind):
    source = Image.new("RGBA" if kind == "RGBA" else "RGB", (23, 37), "black")
    with source:
        if kind == "transparency":
            source.info["transparency"] = (0, 0, 0)
        elif kind == "exif":
            source.getexif()[274] = 6
        elif kind == "lazy":
            path = tmp_path / "page.png"
            source.save(path)
            source = Image.open(path)
        try:
            result = semantics.geometry_analysis_image(
                source, AppSettings(), 0, prepare=semantics.page_template_analysis_image,
                allow_borrow=True)
            try:
                assert result is not source
                assert result.size == source.size and result.tobytes() == source.tobytes()
            finally:
                result.close()
        finally:
            if kind == "lazy":
                source.close()


@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
def test_nominal_compact_gray_review_geometry_and_boxes_match_rgb(monkeypatch, transform):
    from picture_capture.models import Entry
    from picture_capture.ui.review_crop_geometry import compact_seed_geometry_allowed
    settings = AppSettings(layout_transform=transform, follow_column_deformation=False,
                           profile_header_mode="auto", profile_footer_mode="none",
                           profile_side_content_mode="none", columns=2)
    with Image.new("L", (320, 440), 17) as plane, plane.convert("RGB") as rgb:
        expected_settings, expected = app._review_crop_context(rgb, settings, 500, 1)
        assert compact_seed_geometry_allowed(settings, 1)
        native = Image.Image.convert
        def convert(image, *args, **kwargs):
            assert image is not plane, "nominal geometry expanded a full page"
            return native(image, *args, **kwargs)
        monkeypatch.setattr(Image.Image, "convert", convert)
        actual_settings, actual = app._review_crop_context(plane, settings, 500, 1)
        assert actual == expected and actual_settings == expected_settings
        for word, x, y in [("字", 60, 70), ("詞語", 120, 150), ("", 318, 438)]:
            entry = Entry(x=x, y=y, word=word)
            box = app._review_line_box(entry, actual, plane, actual_settings)
            assert box == app._review_line_box(entry, expected, rgb, expected_settings)
            with plane.crop(box) as mono, mono.convert("RGB") as expanded, rgb.crop(box) as ordinary:
                assert expanded.tobytes() == ordinary.tobytes()


@pytest.mark.parametrize("change", [
    {"follow_column_deformation": True},
    {"profile_header_mode": "present"},
    {"profile_footer_mode": "present"},
    {"profile_side_content_mode": "left"},
])
def test_compact_seed_uses_rgb_fallback_for_mask_or_deformation(change):
    from picture_capture.ui.review_crop_geometry import compact_seed_geometry_allowed
    settings = AppSettings(**change)
    assert not compact_seed_geometry_allowed(settings, 0)
