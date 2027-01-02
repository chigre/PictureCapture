"""One-page training reuse preserves pixels, metadata and independent roles."""
from types import SimpleNamespace as NS

import numpy as np
import pytest
from PIL import Image, ImageDraw

from picture_capture.models import AppSettings
from picture_capture.preprocess.page_pixels import normalize_page_rgb
from picture_capture.training.page_pixels import shared_training_page, staged_rgb
from picture_capture.preprocess.analysis_snapshot import analysis_snapshot_scope, reuse_analysis_image
from picture_capture.layout.physical_snapshot import (
    physical_snapshot_scope, native_ops, physical_snapshot_key,
    remember_physical_snapshot, read_physical_snapshot,
)


def test_staged_decode_reused_and_mutation_isolated(tmp_path):
    path = tmp_path / "scan.png"
    with Image.new("RGB", (120, 160), "white") as image:
        image.save(path)
    calls = []
    def open_image(path):
        calls.append(path)
        return Image.open(path)

    @shared_training_page
    def export():
        with staged_rgb(path, open_image, normalize_page_rgb) as first:
            first.putpixel((0, 0), (0, 0, 0))
            first.info["new"] = "changed"
        with staged_rgb(path, open_image, normalize_page_rgb) as second:
            assert second.getpixel((0, 0)) == (255, 255, 255)
            assert "new" not in second.info
        with Image.new("RGB", (120, 160), "red") as image:
            image.save(path)
        with staged_rgb(path, open_image, normalize_page_rgb) as changed:
            assert changed.getpixel((0, 0)) == (255, 0, 0)
    export()
    assert len(calls) == 2
    with staged_rgb(path, open_image, normalize_page_rgb):
        pass
    assert len(calls) == 3


def test_analysis_scope_copies_and_invalidates_on_pixel_change():
    calls = []
    @reuse_analysis_image
    def builder(image, settings=None, *, ink_mask=None):
        calls.append(1)
        result = image.copy()
        result.info["nested"] = {"n": 1}
        return result
    with Image.new("RGB", (40, 50), "white") as image, analysis_snapshot_scope():
        with builder(image) as first:
            first.info["nested"]["n"] = 9
            first.putpixel((0, 0), (0, 0, 0))
        with builder(image) as second:
            assert second.info["nested"] == {"n": 1}
            assert second.getpixel((0, 0)) == (255, 255, 255)
        image.putpixel((0, 0), (0, 0, 0))
        with builder(image) as third:
            assert third.getpixel((0, 0)) == (0, 0, 0)
    assert len(calls) == 2


def test_physical_snapshot_owns_independent_graph_and_exact_inputs():
    settings = AppSettings()
    with Image.new("RGB", (40, 50), "white") as image, physical_snapshot_scope():
        factory = object
        ops = native_ops(factory)
        assert native_ops(factory) is ops
        key = physical_snapshot_key(image, settings, 3, ops)
        line = NS(role="body", patch=np.ones((3, 3)))
        result = (NS(lines=[line], modes=[NS(lines=[line])]), settings, {})
        remember_physical_snapshot(key, result)
        line.role = "entry"
        first, _, _ = read_physical_snapshot(key)
        assert first.lines[0].role == "body"
        assert first.lines[0] is first.modes[0].lines[0]
        first.lines[0].patch[:] = 0
        second, _, _ = read_physical_snapshot(key)
        assert second.lines[0].patch.sum() == 9
        assert read_physical_snapshot(physical_snapshot_key(image, settings, 4, ops)) is None
        assert physical_snapshot_key(image, settings, 3, object()) is None
        image.putpixel((0, 0), (0, 0, 0))
        assert read_physical_snapshot(physical_snapshot_key(image, settings, 3, ops)) is None


def test_composed_physical_snapshot_avoids_second_inference(monkeypatch):
    from picture_capture.layout import composition
    from picture_capture.design import layout_policy
    settings = AppSettings(ordinary_auto_layout=False)
    calls = []
    def infer(*args, **kwargs):
        calls.append(1)
        return NS(columns=[], indent_type="none"), settings, {}
    monkeypatch.setattr(layout_policy, "_RAW_INFER_DICTIONARY_PAGE_LAYOUT", infer)
    with Image.new("RGB", (100, 140), "white") as image, physical_snapshot_scope():
        a = composition.infer_composed_physical_page_layout(image, settings, page_index=2)
        b = composition.infer_composed_physical_page_layout(image, settings, page_index=2)
        assert a[0] is not b[0]
        assert len(calls) == 1
        composition.infer_composed_physical_page_layout(image, settings, page_index=3)
        assert len(calls) == 2


@pytest.mark.parametrize("kind", ["alpha", "palette", "exif", "gray", "rgb"])
def test_staged_rgb_matches_canonical_normalizer_on_cache_miss_and_hit(tmp_path, kind):
    path = tmp_path / ("scan.jpg" if kind == "exif" else "scan.png")
    if kind == "alpha":
        with Image.new("RGBA", (17, 29), (20, 50, 80, 0)) as image:
            image.putpixel((1, 2), (0, 0, 0, 128))
            image.save(path)
    elif kind == "palette":
        with Image.new("P", (17, 29), 0) as image:
            image.putpalette([0, 0, 0, 255, 0, 0] + [0] * 762)
            image.putpixel((1, 2), 1)
            image.save(path, transparency=0)
    elif kind == "exif":
        with Image.new("RGB", (17, 29), "white") as image:
            ImageDraw.Draw(image).rectangle((0, 0, 7, 9), fill="black")
            exif = Image.Exif()
            exif[274] = 6
            image.save(path, exif=exif)
    else:
        with Image.new("L" if kind == "gray" else "RGB", (17, 29), 127) as image:
            image.save(path)
    with Image.open(path) as opened, normalize_page_rgb(opened) as expected:
        signature = (expected.mode, expected.size, expected.tobytes())
    calls = []
    def open_image(path):
        calls.append(path)
        return Image.open(path)

    @shared_training_page
    def run():
        for _ in range(2):
            with staged_rgb(path, open_image, normalize_page_rgb) as actual:
                assert (actual.mode, actual.size, actual.tobytes()) == signature
                actual.putpixel((0, 0), (1, 2, 3))
    run()
    assert len(calls) == 1



@pytest.mark.parametrize("mode", ["auto", "fixed", "adaptive"])
def test_projection_estimate_exact_numeric_input_and_owned_result(monkeypatch, mode):
    from dataclasses import replace
    from picture_capture.layout import detector_legacy as detector
    settings = AppSettings(analysis_threshold_mode=mode,
                           layout_columns_policy="fixed", columns=2)
    calls = []
    native = detector._projection_layout_from_gray
    def count(*args, **kwargs):
        calls.append(1)
        return native(*args, **kwargs)
    monkeypatch.setattr(detector, "_projection_layout_from_gray", count)
    with Image.new("RGB", (480, 640), "white") as source:
        draw = ImageDraw.Draw(source)
        for y in range(40, 600, 30):
            draw.rectangle((40, y, 200, y+12), fill="black")
            draw.rectangle((270, y, 430, y+12), fill="black")
        expected = detector._projection_layout_estimate(source, settings)
        calls.clear()
        with physical_snapshot_scope():
            first = detector._projection_layout_estimate(source, settings)
            assert first == expected
            first.manual_x = -999
            # A presentation-only setting cannot affect the pixel estimator.
            equivalent = replace(settings, keyboard_scroll_units=7)
            second = detector._projection_layout_estimate(source, equivalent)
            assert second == expected and len(calls) == 1
            assert second is not first
            for changed in (
                replace(settings, columns=1),
                replace(settings, layout_column_separator_mode="absent"),
                replace(settings, darkness_threshold=600),
                replace(settings, analysis_threshold_mode="fixed" if mode != "fixed" else "auto"),
            ):
                previous_count = len(calls)
                assert changed != settings
                changed_expected = native(
                    np.asarray(source.convert("L"), dtype=np.uint8),
                    changed, source.size, 1.0,
                )
                changed_result = detector._projection_layout_estimate(source, changed)
                assert changed_result == changed_expected
                assert len(calls) == previous_count + 1
            assert len(calls) == 5
            source.putpixel((100, 100), (0, 0, 0) if source.getpixel((100, 100)) != (0, 0, 0)
                            else (255, 255, 255))
            detector._projection_layout_estimate(source, settings)
            assert len(calls) == 6
        detector._projection_layout_estimate(source, settings)
        assert len(calls) == 7


def test_projection_estimate_custom_mask_never_reused(monkeypatch):
    from picture_capture.layout import detector_legacy as detector
    calls = []
    native = detector._analysis_ink_mask
    def mask(*args):
        calls.append(1)
        return native(*args)
    monkeypatch.setattr(detector, "_analysis_ink_mask", mask)
    with Image.new("RGB", (400, 600), "white") as image, physical_snapshot_scope():
        ImageDraw.Draw(image).rectangle((80, 100, 300, 500), fill="black")
        settings = AppSettings()
        detector._projection_layout_estimate(image, settings)
        detector._projection_layout_estimate(image, settings)
    assert len(calls) == 2
