"""Issue #562 round 14: nominal and deformable geometry ownership."""
from __future__ import annotations

import inspect
from pathlib import Path

from PIL import Image
import pytest
from picture_capture import processing as facade
from picture_capture import processing_core as core
from picture_capture.geometry import geometry_construction
from picture_capture.models import AppSettings

ROOT = Path(__file__).resolve().parents[1] / "src" / "picture_capture"


def settings(*, deform=False, transform="identity"):
    value = AppSettings()
    value.columns = 2
    value.manual_x = 10
    value.column_width = 40
    value.gutter = 15
    value.start_y = 10
    value.bottom_y = 85
    value.crop_to_bottom_y = True
    value.follow_column_deformation = deform
    value.column_start_offsets = [4, -2]
    value.layout_transform = transform
    return value


def test_public_functions_keep_signatures_and_identity():
    assert len(list(ROOT.glob("*.py"))) == 5
    assert (ROOT / "geometry/geometry_construction.py").is_file()
    assert not (ROOT / "geometry_construction.py").exists()
    for name, args in (
        ("_derive_nominal_geometry_canonical", ["image_width", "image_height", "settings"]),
        ("derive_nominal_geometry", ["image_width", "image_height", "settings"]),
        ("_derive_geometry_canonical", ["image", "settings"]),
        ("derive_geometry", ["image", "settings"]),
    ):
        fn = getattr(core, name)
        assert fn.__module__ == "picture_capture.processing_core"
        assert list(inspect.signature(fn).parameters) == args
    assert core.Geometry.__module__ == "picture_capture.processing_core"
    assert core.ColumnPath.__module__ == "picture_capture.processing_core"


def test_nominal_geometry_equivalence_and_live_offset_patch(monkeypatch):
    cfg = settings()
    got = core._derive_nominal_geometry_canonical(180, 100, cfg)
    direct = geometry_construction.derive_nominal_geometry_canonical(
        180, 100, cfg,
        source_px_fn=core._source_px,
        offsets_fn=core._column_start_offsets_canonical,
        apply_offsets_fn=core.apply_column_start_offsets,
        column_path_cls=core.ColumnPath, geometry_cls=core.Geometry,
    )
    assert type(got) is core.Geometry
    assert got.column_starts == direct.column_starts
    assert got.column_widths == direct.column_widths
    assert got.column_starts == [14, 63]
    assert (got.top, got.bottom) == (10, 85)
    assert all(type(path) is core.ColumnPath for path in got.column_paths)
    original = core._column_start_offsets_canonical
    monkeypatch.setattr(facade, "_column_start_offsets_canonical", lambda *_: [0, 0])
    adjusted = core._derive_nominal_geometry_canonical(180, 100, cfg)
    assert adjusted.column_starts == [10, 65]
    monkeypatch.setattr(facade, "_column_start_offsets_canonical", original)


def test_transformed_nominal_geometry_keeps_source_image_coordinates():
    cfg = settings(transform="rotate_cw90")
    result = core.derive_nominal_geometry(180, 100, cfg)
    assert type(result) is core.Geometry
    assert result.source_size == (180, 100)
    assert result.transform.kind == "rotate_cw90"
    assert result.transform.canonical_size(result.source_size) == (100, 180)
    assert result.column_starts[0] == 14


def test_actual_geometry_straight_column_and_live_deformation_hook(monkeypatch):
    cfg = settings()
    img = Image.new("RGB", (180, 100), "white")
    g = core.derive_geometry(img, cfg)
    assert g.column_starts == [14, 63]
    assert (g.top, g.bottom) == (10, 85)
    assert g.source_size == img.size
    assert type(g) is core.Geometry
    assert all(type(v) is core.ColumnPath for v in g.column_paths)

    cfg.follow_column_deformation = True
    original = core._estimate_column_paths
    calls = []
    def estimator(analysis, scale, starts, widths, top, bottom, settings, extra):
        calls.append((scale, tuple(starts), top, bottom))
        return [core.ColumnPath([(top, left), (bottom, left)]) for left in starts]
    monkeypatch.setattr(facade, "_estimate_column_paths", estimator)
    curved = core._derive_geometry_canonical(img, cfg)
    assert len(curved.column_paths) == 2
    assert len(calls) == 1
    assert type(curved) is core.Geometry
    monkeypatch.setattr(facade, "_estimate_column_paths", original)


def test_derive_geometry_observes_current_canonical_builder(monkeypatch):
    cfg = settings(transform="mirror_x")
    img = Image.new("RGB", (180, 100), "white")
    original = core._derive_geometry_canonical
    seen = []
    def builder(canonical, settings):
        seen.append(canonical.size)
        return original(canonical, settings)
    monkeypatch.setattr(facade, "_derive_geometry_canonical", builder)
    g = core.derive_geometry(img, cfg)
    assert seen == [(180, 100)]
    assert g.transform.kind == "mirror_x"
    assert g.source_size == img.size
    monkeypatch.setattr(facade, "_derive_geometry_canonical", original)



@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_cw90", "rotate_ccw90"])
@pytest.mark.parametrize("size", [(1, 1), (180, 100), (2400, 3200)])
@pytest.mark.parametrize("footer", [False, True])
def test_straight_geometry_matches_nominal_without_analysis(monkeypatch, transform, size, footer):
    cfg = settings(transform=transform)
    cfg.crop_to_bottom_y = footer
    monkeypatch.setattr(core, "_analysis_image", lambda *_: pytest.fail("straight columns resized page"))
    with Image.new("RGB", size, "white") as image:
        assert core.derive_geometry(image, cfg) == core.derive_nominal_geometry(*size, cfg)
        assert image.getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.parametrize("failure", [False, True])
def test_geometry_releases_owned_buffers_even_with_retained_references(monkeypatch, failure):
    cfg = settings(deform=True, transform="mirror_x")
    images = []
    source = Image.new("RGB", (180, 100), "white")
    real_normalize = core.normalize_page_rgb
    real_analysis = core._analysis_image

    def normalize(image):
        output = real_normalize(image)
        images.append(output)
        return output

    def analysis(image):
        images.append(image)
        output, scale = real_analysis(image)
        images.append(output)
        return output, scale

    def estimate(image, scale, starts, widths, top, bottom, *args):
        assert image.getpixel((0, 0)) == (255, 255, 255)
        if failure:
            raise RuntimeError("injected estimate failure")
        return [core.ColumnPath([(top, x), (bottom, x)]) for x in starts]

    monkeypatch.setattr(core, "normalize_page_rgb", normalize)
    monkeypatch.setattr(core, "_analysis_image", analysis)
    monkeypatch.setattr(core, "_estimate_column_paths", estimate)
    if failure:
        with pytest.raises(RuntimeError, match="injected estimate failure"):
            core.derive_geometry(source, cfg)
    else:
        assert core.derive_geometry(source, cfg).source_size == source.size
    assert len(images) >= 3
    for image in images:
        with pytest.raises(ValueError):
            image.getpixel((0, 0))
    assert source.getpixel((0, 0)) == (255, 255, 255)
    source.close()


def test_analysis_small_image_transfers_normalized_buffer_and_keeps_source():
    from picture_capture.preprocess.core_analysis_pixels import analysis_image
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    with Image.new("RGBA", (20, 30), (50, 90, 100, 128)) as image:
        normalized = normalize_page_rgb(image)
        expected = normalized.tobytes()
        result, scale = analysis_image(image, 100, normalize_rgb_fn=lambda _: normalized)
        assert result is normalized and scale == 1
        assert result.tobytes() == expected
        result.close()
        assert image.getpixel((0, 0)) == (50, 90, 100, 128)



@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_cw90", "rotate_ccw90"])
def test_loaded_plain_rgb_straight_geometry_uses_no_pixel_copy(monkeypatch, transform):
    cfg = settings(transform=transform)
    image = Image.new("RGB", (2400, 3200), "white")
    expected = core.derive_nominal_geometry(*image.size, cfg)
    monkeypatch.setattr(Image.Image, "copy", lambda *_: pytest.fail("unexpected full-page copy"))
    assert core.derive_geometry(image, cfg) == expected
    assert image.getpixel((0, 0)) == (255, 255, 255)
    image.close()


@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L"])
def test_geometry_fast_path_matches_legacy_with_exif_and_alpha(monkeypatch, orientation, mode):
    image = Image.new(mode, (180, 100))
    image.getexif()[274] = orientation
    for transform in ("identity", "mirror_x", "rotate_cw90", "rotate_ccw90"):
        cfg = settings(transform=transform)
        actual = core.derive_geometry(image, cfg)
        # Direct leaf call omits the optional nominal fast path.
        legacy = geometry_construction.derive_geometry(
            image, cfg, normalize_rgb_fn=core.normalize_page_rgb,
            transform_cls=core.LayoutTransform, derive_canonical_fn=core._derive_geometry_canonical,
        )
        assert actual == legacy
    image.close()


def test_geometry_fast_path_keeps_injected_normalizer(monkeypatch):
    cfg = settings()
    image = Image.new("RGB", (80, 100))
    seen = []
    original = core.normalize_page_rgb
    def normalize(value):
        seen.append(value)
        return original(value)
    monkeypatch.setattr(core, "normalize_page_rgb", normalize)
    assert core.derive_geometry(image, cfg).source_size == image.size
    assert seen == [image]
    image.close()
