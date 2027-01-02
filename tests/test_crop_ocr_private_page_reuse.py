"""Exact page-pixel ownership and crop publication parity on private workers."""
from dataclasses import asdict
from hashlib import sha256

import numpy as np
import pytest
from PIL import Image, ImageDraw

from picture_capture import processing_core as core
from picture_capture.models import AppSettings, Entry
from picture_capture.preprocess import page_pixels as pixels
from picture_capture.geometry import page_runtime_context as owner


@pytest.mark.parametrize("kind", ["plain", "rotated", "transparent", "rgba", "injected"])
def test_rgb_array_snapshot_is_independent_and_matches_normalization(kind):
    source = Image.new("RGBA" if kind == "rgba" else "RGB", (37, 53), "white")
    source.putpixel((3, 7), (7, 31, 92, 123) if kind == "rgba" else (7, 31, 92))
    if kind == "rotated":
        source.getexif()[274] = 6
    if kind == "transparent":
        source.info["transparency"] = (255, 255, 255)
    calls = []
    def injected(image):
        calls.append(image)
        return pixels.normalize_page_rgb(image)
    normalizer = injected if kind == "injected" else pixels.normalize_page_rgb
    with source, pixels.normalize_page_rgb(source) as normalized:
        expected = np.array(normalized)
        result = pixels.normalized_rgb_array_snapshot(source, normalizer)
        assert np.array_equal(result, expected)
        assert pixels.is_plain_normalized_rgb(source, normalizer) is (kind == "plain")
        assert len(calls) == int(kind == "injected")
        source.putpixel((3, 7), (0, 0, 0, 255) if kind == "rgba" else (0, 0, 0))
    assert np.array_equal(result, expected)


@pytest.mark.parametrize("header", ["none", "present"])
@pytest.mark.parametrize("follow", [False, True])
def test_private_geometry_borrows_only_unmasked_analysis(header, follow):
    settings = AppSettings(columns=1, manual_x=10, column_width=180,
        character_height=20, row_padding=2, start_y=10,
        follow_column_deformation=follow, profile_header_mode=header,
        profile_footer_mode="none")
    with Image.new("RGB", (200, 300), "black") as image:
        original = image.tobytes()
        old_source, effective, old_analysis, expected = core._page_geometry_context(image, settings, 0)
        try:
            provider = core._single_line_geometry_provider()
            source, actual_settings, analysis, actual = provider(image, settings, 0)
            try:
                assert source is image
                assert (analysis is image) is (header == "none")
                assert actual_settings == effective
                assert asdict(actual) == asdict(expected)
                assert analysis.tobytes() == old_analysis.tobytes()
                assert image.tobytes() == original
            finally:
                if analysis is not image:
                    analysis.close()
        finally:
            old_source.close()
            old_analysis.close()
        assert image.tobytes() == original


@pytest.mark.parametrize("mode", ["RGB", "L", "P"])
@pytest.mark.parametrize("header", ["none", "present"])
def test_single_line_export_native_private_context_exact_output(tmp_path, monkeypatch, mode, header):
    page = tmp_path / "page.png"
    with Image.new(mode, (240, 400), "white" if mode != "P" else 0) as scan:
        if mode == "P":
            scan.putpalette([255, 255, 255, 0, 0, 0])
        draw = ImageDraw.Draw(scan)
        draw.rectangle((20, 70, 90, 93), fill=1 if mode == "P" else "black")
        scan.save(page, **({"transparency": 0} if mode == "P" else {}))
    source_hash = sha256(page.read_bytes()).digest()
    settings = AppSettings(columns=1, manual_x=10, column_width=200,
        start_y=0, character_height=35, row_padding=5,
        follow_column_deformation=False, profile_header_mode=header)
    rows = [Entry("first", 10, 65), Entry("second", 10, 150)]
    baseline, candidate = tmp_path / "old", tmp_path / "new"
    baseline.mkdir()
    candidate.mkdir()
    # Force the public detached geometry route and old normalizer for A,
    # then exercise the production file-owned path for B.
    from picture_capture.crop import single_line_export as crop
    with monkeypatch.context() as patch:
        patch.setattr(core, "_single_line_geometry_provider", lambda: core._page_geometry_context)
        patch.setattr(crop, "normalize_owned_decoder_rgb", lambda opened, fn: fn(opened))
        first = core.split_single_lines(page, rows, settings, baseline, page_sections=[])
    second = core.split_single_lines(page, rows, settings, candidate, page_sections=[])
    assert first == second
    assert {p.name: p.read_bytes() for p in baseline.iterdir()} == {
        p.name: p.read_bytes() for p in candidate.iterdir()}
    assert sha256(page.read_bytes()).digest() == source_hash


def test_private_geometry_provider_preserves_injected_context(monkeypatch):
    def custom(*args):
        return args
    monkeypatch.setattr(core, "_page_geometry_context", custom)
    assert core._single_line_geometry_provider() is custom



@pytest.mark.parametrize("follow", [False, True])
@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_cw90", "rotate_ccw90"])
def test_whole_entry_plan_reuses_page_geometry_with_auxiliary_lines(monkeypatch, follow, transform):
    from types import SimpleNamespace
    from picture_capture.geometry import page_runtime_context
    settings = AppSettings(columns=1, manual_x=10, column_width=180,
        start_y=10, character_height=20, row_padding=3,
        follow_column_deformation=follow, profile_header_mode="present",
        profile_footer_mode="none", layout_transform=transform)
    calls = []
    original = page_runtime_context.page_geometry_context
    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(page_runtime_context, "page_geometry_context", counted)
    with Image.new("RGB", (240, 400), "white") as image:
        ImageDraw.Draw(image).rectangle((10, 50, 80, 90), fill="black")
        before = image.tobytes()
        rows = [Entry("one", 10, 70), Entry("two", 10, 170)]
        auxiliary = [SimpleNamespace(x=10, y=130)]
        assert core._native_crop_geometry_enabled()
        with monkeypatch.context() as patch:
            patch.setattr(core, "_native_crop_geometry_enabled", lambda: False)
            expected = core.build_page_crop_plan(
                image, rows, [], settings, auxiliary_lines=auxiliary,
            )
        assert len(calls) == 2
        calls.clear()
        actual = core.build_page_crop_plan(image, rows, [], settings, auxiliary_lines=auxiliary)
        assert len(calls) == 1
        assert core.page_crop_plan_dict(actual) == core.page_crop_plan_dict(expected)
        assert image.tobytes() == before


def test_native_crop_geometry_reuse_keeps_alternate_base_callback(monkeypatch):
    original = core._base_entry_crop_pieces
    monkeypatch.setattr(core, "_base_entry_crop_pieces", lambda *a, **kw: original(*a, **kw))
    assert not core._native_crop_geometry_enabled()
