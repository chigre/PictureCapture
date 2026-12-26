from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

import picture_capture.ui.overlay_opacity as opacity
from picture_capture.models import AppSettings
from picture_capture.ui.overlay_line_anchor import one_sided_line_coordinates
from picture_capture.ui.overlay_opacity import (
    clear_alpha_line_photos,
    create_alpha_canvas_line,
    normalize_opacity,
    release_alpha_line_photos,
    render_alpha_line_overlay,
)
from picture_capture.ui.settings import schema


def test_opacity_values_are_clamped_to_visible_percentage_range():
    assert normalize_opacity(-10) == 0.0
    assert normalize_opacity(0) == 0.0
    assert normalize_opacity(37.5) == 37.5
    assert normalize_opacity(100) == 100.0
    assert normalize_opacity(180) == 100.0


def test_true_alpha_line_overlay_uses_rgba_not_stipple_simulation():
    overlay, left, top = render_alpha_line_overlay(
        [10, 10, 90, 10], color="#ff0000", width=4, opacity=50,
    )
    assert overlay.mode == "RGBA"
    assert left < 10 and top < 10
    alpha = overlay.getchannel("A")
    assert alpha.getbbox() is not None
    assert 120 <= alpha.getextrema()[1] <= 160


def test_headword_and_guide_one_sided_geometry_remains_unchanged():
    assert one_sided_line_coordinates(
        (10.0, 20.0, 90.0, 20.0), width=5, growth="down"
    ) == (10.0, 22.0, 90.0, 22.0)
    assert one_sided_line_coordinates(
        (30.0, 10.0, 30.0, 90.0), width=5, growth="right"
    ) == (32.0, 10.0, 32.0, 90.0)


def test_direct_canvas_line_anchors_full_opacity_before_native_render():
    calls = []

    class Canvas:
        def create_line(self, *coordinates, **options):
            calls.append((coordinates, dict(options)))
            return 17

    owner = SimpleNamespace(canvas=Canvas())
    result = create_alpha_canvas_line(
        owner,
        (100.0, 10.0, 100.0, 90.0),
        fill="#000",
        width=5.0,
        opacity=100.0,
        smooth=True,
    )
    assert result == 17
    assert calls == [((102.0, 10.0, 102.0, 90.0), {
        "fill": "#000", "width": 5.0, "smooth": True,
    })]


def test_direct_canvas_line_anchors_hidden_path_before_native_render():
    calls = []

    class Canvas:
        def create_line(self, *coordinates, **options):
            calls.append((coordinates, dict(options)))
            return 18

    owner = SimpleNamespace(canvas=Canvas())
    result = create_alpha_canvas_line(
        owner,
        (20.0, 50.0, 120.0, 50.0),
        fill="#000",
        width=5.0,
        opacity=0.0,
    )
    assert result == 18
    assert calls[0][0] == (20.0, 52.0, 120.0, 52.0)
    assert calls[0][1]["state"] == "hidden"


def test_direct_canvas_line_anchors_semitransparent_overlay(monkeypatch):
    seen = {}

    class Canvas:
        def create_image(self, left, top, **options):
            seen["image"] = (left, top, dict(options))
            return 19

    def fake_render(coordinates, **kwargs):
        seen["coordinates"] = list(coordinates)
        seen["render_kwargs"] = dict(kwargs)
        return Image.new("RGBA", (1, 1)), 3, 4

    monkeypatch.setattr(opacity, "render_alpha_line_overlay", fake_render)
    monkeypatch.setattr(opacity.ImageTk, "PhotoImage", lambda _image: object())
    owner = SimpleNamespace(canvas=Canvas())
    result = create_alpha_canvas_line(
        owner,
        (20.0, 50.0, 120.0, 50.0),
        fill="#000",
        width=5.0,
        opacity=40.0,
    )
    assert result == 19
    assert seen["coordinates"] == [20.0, 52.0, 120.0, 52.0]
    assert seen["render_kwargs"]["opacity"] == 40.0
    assert 19 in owner.__dict__["_pc_alpha_line_photos"]


def test_alpha_photo_lifetime_helpers_match_previous_cleanup_semantics():
    owner = SimpleNamespace()
    owner.__dict__["_pc_alpha_line_photos"] = {3: object(), 4: object()}
    release_alpha_line_photos(owner, [3])
    assert set(owner.__dict__["_pc_alpha_line_photos"]) == {4}
    clear_alpha_line_photos(owner)
    assert owner.__dict__["_pc_alpha_line_photos"] == {}


def test_native_opacity_fields_roundtrip_and_old_projects_default_to_40(tmp_path: Path):
    settings = AppSettings()
    assert settings.guide_opacity == 60.0
    assert settings.headword_marker_opacity == 60.0
    settings.guide_opacity = 42.5
    settings.headword_marker_opacity = 65
    path = tmp_path / "settings.json"
    settings.to_json(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["guide_opacity"] == 42.5
    assert payload["headword_marker_opacity"] == 65.0
    reopened = AppSettings.from_json(path)
    assert reopened.guide_opacity == 42.5
    assert reopened.headword_marker_opacity == 65.0

    payload.pop("guide_opacity")
    payload.pop("headword_marker_opacity")
    path.write_text(json.dumps(payload), encoding="utf-8")
    legacy = AppSettings.from_json(path)
    assert legacy.guide_opacity == 40.0
    assert legacy.headword_marker_opacity == 40.0


def test_native_json_persistence_preserves_runtime_clamping_contract(tmp_path: Path):
    settings = AppSettings(guide_opacity=-20, headword_marker_opacity=180)
    assert settings.guide_opacity == 0.0
    assert settings.headword_marker_opacity == 100.0
    settings.guide_opacity = 250
    settings.headword_marker_opacity = -5
    assert settings.guide_opacity == 100.0
    assert settings.headword_marker_opacity == 0.0
    settings.guide_opacity = -20
    settings.headword_marker_opacity = 180
    path = tmp_path / "settings.json"
    settings.to_json(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["guide_opacity"] == 0.0
    assert payload["headword_marker_opacity"] == 100.0
    reopened = AppSettings.from_json(path)
    assert reopened.guide_opacity == 0.0
    assert reopened.headword_marker_opacity == 100.0


def test_settings_center_owns_line_opacity_statically():
    fields = {name for _label, name, _cast in schema.FIELDS}
    assert {"guide_opacity", "headword_marker_opacity"} <= fields
    display = list(schema.DISPLAY_FIELDS)
    assert display.index("marker_height") < display.index("headword_marker_opacity")
    assert display.index("headword_marker_opacity") < display.index("guide_width")
    assert display.index("guide_width") < display.index("guide_opacity")
    assert schema.SETTING_UNITS["guide_opacity"] == "%"
    assert schema.SETTING_SPIN["headword_marker_opacity"] == (0.0, 100.0, 5.0)
    assert "只向下方扩展" in schema.SETTING_HELP["marker_height"]
    assert "只向右侧扩展" in schema.SETTING_HELP["guide_width"]


def test_app_and_bootstrap_have_direct_static_line_opacity_ownership():
    root = Path(__file__).resolve().parents[1]
    app = (root / "src/picture_capture/app.py").read_text(encoding="utf-8")
    gui = (root / "src/picture_capture/bootstrap/gui.py").read_text(encoding="utf-8")
    guard = (root / "scripts/architecture_guard.py").read_text(encoding="utf-8")
    illustration = (root / "src/picture_capture/illustration/fill_opacity.py").read_text(encoding="utf-8")
    assert "create_alpha_canvas_line" in app
    state = (root / "src/picture_capture/ui/quick_state.py").read_text(encoding="utf-8")
    display = (root / "src/picture_capture/ui/compact_display_menu.py").read_text(encoding="utf-8")
    assert '"guide_opacity": float' in state and '"headword_marker_opacity": float' in state
    assert 'value(row, "不透明%", "guide_opacity", 3)' in display
    assert 'value(row, "不透明%", "headword_marker_opacity", 3)' in display
    assert "install_overlay_opacity_runtime" not in gui
    assert not (root / "src/picture_capture/overlay_opacity_runtime.py").exists()
    assert '"overlay_opacity_runtime.py"' not in guard
    assert "render_alpha_polygon_overlay" in illustration
    assert "overlay_opacity_runtime" not in illustration


def test_alpha_line_owned_supersample_released_on_success_and_resize_failure(monkeypatch):
    import pytest

    originals = []
    original_new = Image.new
    def tracked_new(*args, **kwargs):
        image = original_new(*args, **kwargs)
        originals.append(image)
        return image

    with monkeypatch.context() as patch:
        patch.setattr(opacity.Image, "new", tracked_new)
        overlay, _, _ = render_alpha_line_overlay(
            [10, 10, 90, 10], color="#ff0000", width=4, opacity=50,
        )
    try:
        assert overlay.getchannel("A").getbbox() is not None
        with pytest.raises(ValueError):
            originals[0].getpixel((0, 0))
    finally:
        overlay.close()
    originals.clear()
    with monkeypatch.context() as patch:
        patch.setattr(opacity.Image, "new", tracked_new)
        def fail(*args, **kwargs):
            raise RuntimeError("synthetic resize failure")
        patch.setattr(Image.Image, "resize", fail)
        with pytest.raises(RuntimeError, match="synthetic resize failure"):
            render_alpha_line_overlay(
                [10, 10, 90, 10], color="#ff0000", width=4, opacity=50,
            )
    assert len(originals) == 1
    with pytest.raises(ValueError):
        originals[0].getpixel((0, 0))


def test_alpha_line_closes_private_pillow_buffer_even_if_tk_copy_fails(monkeypatch):
    import pytest

    for failure in (False, True):
        rendered = Image.new("RGBA", (5, 7), (17, 23, 41, 102))
        photo = object()
        owner = SimpleNamespace(canvas=SimpleNamespace(create_image=lambda *a, **k: 19))
        def copy_to_tk(image):
            assert image is rendered and image.getpixel((0, 0)) == (17, 23, 41, 102)
            if failure:
                raise RuntimeError("synthetic Tk copy failure")
            return photo
        monkeypatch.setattr(opacity, "render_alpha_line_overlay", lambda *a, **k: (rendered, 3, 4))
        monkeypatch.setattr(opacity.ImageTk, "PhotoImage", copy_to_tk)
        if failure:
            with pytest.raises(RuntimeError, match="synthetic Tk copy failure"):
                create_alpha_canvas_line(owner, (0, 0, 5, 5), fill="#000", width=2, opacity=50)
            assert "_pc_alpha_line_photos" not in vars(owner)
        else:
            assert create_alpha_canvas_line(
                owner, (0, 0, 5, 5), fill="#000", width=2, opacity=50,
            ) == 19
            assert owner._pc_alpha_line_photos == {19: photo}
        with pytest.raises(ValueError):
            rendered.getpixel((0, 0))


def test_redraw_reuses_only_exact_live_line_raster_and_releases_scope(monkeypatch):
    import gc
    import weakref
    class Photo:
        def __init__(self, image):
            self.pixels = image.tobytes()
    class Canvas:
        def __init__(self):
            self.index = 0
        def create_image(self, *args, **kwargs):
            self.index += 1
            return self.index
    made = []
    def factory(image):
        photo = Photo(image)
        made.append(weakref.ref(photo))
        return photo
    monkeypatch.setattr(opacity.ImageTk, "PhotoImage", factory)
    view = SimpleNamespace(canvas=Canvas())
    def line(coords=(20, 50, 120, 50), color="#000", alpha=40):
        item = create_alpha_canvas_line(view, coords, fill=color, width=5, opacity=alpha)
        return view._pc_alpha_line_photos[item]
    original = line()
    discarded = weakref.ref(line(color="#fff"))
    with opacity.reuse_alpha_line_photos_for_redraw(view, clear=clear_alpha_line_photos):
        clear_alpha_line_photos(view)
        assert line() is original
        assert line((20, 70, 120, 70)) is original
        assert line(alpha=41) is not original
    gc.collect()
    assert discarded() is None
    assert len(made) == 3
    clear_alpha_line_photos(view)
    assert line() is not original


def test_redraw_reuse_budget_and_canvas_identity(monkeypatch):
    from contextlib import nullcontext
    class Canvas:
        def create_image(self, *args, **kwargs):
            return 19
    monkeypatch.setattr(opacity.ImageTk, "PhotoImage", lambda image: object())
    view = SimpleNamespace(canvas=Canvas())
    def paint():
        item = create_alpha_canvas_line(view, (20, 50, 120, 50), fill="#000", width=5, opacity=40)
        return view._pc_alpha_line_photos[item]
    old = paint()
    monkeypatch.setattr(opacity, "_REDRAW_PHOTO_REUSE_BYTES", 1)
    with opacity.reuse_alpha_line_photos_for_redraw(view, clear=clear_alpha_line_photos):
        clear_alpha_line_photos(view)
        assert paint() is not old
    monkeypatch.setattr(opacity, "_REDRAW_PHOTO_REUSE_BYTES", 2 * 1024 * 1024)
    old = paint()
    with opacity.reuse_alpha_line_photos_for_redraw(view, clear=clear_alpha_line_photos):
        clear_alpha_line_photos(view)
        view.canvas = Canvas()
        assert paint() is not old


def test_redraw_reuse_scope_is_reset_on_exception():
    import pytest
    view = SimpleNamespace(canvas=object())
    with pytest.raises(RuntimeError):
        with opacity.reuse_alpha_line_photos_for_redraw(view, clear=clear_alpha_line_photos):
            raise RuntimeError("failed redraw")
    assert opacity._previous_line_photos.get() is None


def test_native_axis_raster_key_matches_fractional_pixels():
    from contextlib import closing
    import random
    rng = random.Random(20261220)
    rasters = {}
    for vertical in (False, True):
        for width in (1, 2, 5, 8):
            for alpha in (15, 60, 97):
                for i in range(80):
                    origin = rng.uniform(-50, 50)
                    perpendicular = rng.uniform(-50, 50)
                    length = rng.choice((30.0, 30.25, 31.5))
                    coords = ((perpendicular, origin, perpendicular, origin + length)
                              if vertical else
                              (origin, perpendicular, origin + length, perpendicular))
                    if i % 2:
                        coords = (*coords[2:], *coords[:2])
                    key, left, top = opacity._straight_line_photo_key(
                        coords, color="#9d042f", width=width, opacity=alpha)
                    with closing(render_alpha_line_overlay(
                        coords, color="#9d042f", width=width, opacity=alpha)[0]) as image:
                        witness = (image.mode, image.size, image.tobytes())
                        assert rasters.setdefault(key, witness) == witness
    assert len(rasters) < 1920 // 2


def test_fractional_axis_reuse_does_not_alias_diagonal_or_alternate_renderer(monkeypatch):
    def key(coords):
        return opacity._straight_line_photo_key(coords, color="#000", width=5, opacity=60)[0]
    first = (10.1, 20.1, 110.1, 20.1)
    second = (10.2, 30.2, 110.2, 30.2)
    assert key(first) == key(second)
    assert key((10.1, 20.1, 110.1, 21.1)) != key((10.2, 30.2, 110.2, 31.2))
    native = opacity.render_alpha_line_overlay
    monkeypatch.setattr(opacity, "render_alpha_line_overlay", lambda *a, **k: native(*a, **k))
    assert key(first) != key(second)
