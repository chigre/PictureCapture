from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

import picture_capture.illustration.fill_opacity as fill
from picture_capture.models import AppSettings, PolygonRegion
from picture_capture.ui.settings import schema


def test_native_field_defaults_clamps_roundtrips_and_legacy_falls_back(tmp_path: Path):
    settings = AppSettings(illustration_fill_opacity=180)
    assert settings.illustration_fill_opacity == 100.0
    settings.illustration_fill_opacity = -5
    assert settings.illustration_fill_opacity == 0.0
    settings.illustration_fill_opacity = 42.5
    path = tmp_path / "settings.json"
    settings.to_json(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["illustration_fill_opacity"] == 42.5
    assert AppSettings.from_json(path).illustration_fill_opacity == 42.5
    payload.pop("illustration_fill_opacity")
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert AppSettings.from_json(path).illustration_fill_opacity == 40.0


def test_alpha_polygon_100_percent_stays_native_and_keeps_tags():
    calls = []
    class Canvas:
        def create_polygon(self, *coordinates, **options):
            calls.append((coordinates, options)); return 7
    owner = SimpleNamespace(canvas=Canvas())
    result = fill.create_alpha_canvas_polygon(
        owner, (10,10,30,10,30,30,10,30), outline="#00f", fill="#ff0",
        width=2, opacity=100, tags=("ppp-overlay", "ppp-polygon"),
    )
    assert result == 7
    assert calls[0][1]["fill"] == "#ff0"
    assert calls[0][1]["tags"] == ("ppp-overlay", "ppp-polygon")


def test_alpha_polygon_zero_percent_keeps_outline_hit_target_without_fill_image():
    class Canvas:
        def __init__(self): self.images = []
        def create_polygon(self, *coordinates, **options): self.options = options; return 8
        def create_image(self, *args, **kwargs): self.images.append((args, kwargs)); return 9
    canvas = Canvas(); owner = SimpleNamespace(canvas=canvas)
    result = fill.create_alpha_canvas_polygon(
        owner, (10,10,30,10,30,30,10,30), outline="#00f", fill="#ff0",
        width=2, opacity=0, tags=("ppp-overlay",),
    )
    assert result == 8
    assert canvas.options["fill"] == ""
    assert canvas.images == []
    assert owner.__dict__.get("_pc_alpha_polygon_records", {}) == {}


def test_alpha_polygon_semitransparent_fill_is_lowered_and_retained(monkeypatch):
    seen = {}
    class Canvas:
        def create_image(self, left, top, **options): seen["image"]=(left,top,options); return 9
        def create_polygon(self, *coordinates, **options): seen["polygon"]=(coordinates,options); return 8
        def tag_lower(self, image_item, polygon_item): seen["lower"]=(image_item,polygon_item)
    monkeypatch.setattr(fill, "render_alpha_polygon_overlay", lambda *a, **k: (Image.new("RGBA", (1,1)), 3, 4))
    monkeypatch.setattr(fill.ImageTk, "PhotoImage", lambda image: object())
    owner = SimpleNamespace(canvas=Canvas())
    result = fill.create_alpha_canvas_polygon(
        owner, (10,10,30,10,30,30,10,30), outline="#00f", fill="#ff0",
        width=2, opacity=40, tags=("ppp-overlay", "ppp-polygon"),
    )
    assert result == 8
    assert seen["polygon"][1]["fill"] == ""
    assert seen["lower"] == (9, 8)
    assert "pc-alpha-illustration-fill" in seen["image"][2]["tags"]
    assert owner.__dict__["_pc_alpha_polygon_records"][8]["image_item"] == 9


def test_refresh_tracks_live_polygon_geometry(monkeypatch):
    seen = {}
    class Canvas:
        def coords(self, item, left, top): seen["coords"]=(item,left,top)
        def itemconfigure(self, item, **kwargs): seen["configured"]=(item,kwargs)
        def tag_lower(self, a, b): seen["lower"]=(a,b)
    monkeypatch.setattr(fill, "render_alpha_polygon_overlay", lambda values, **k: (Image.new("RGBA", (1,1)), 11, 12))
    monkeypatch.setattr(fill.ImageTk, "PhotoImage", lambda image: object())
    owner = SimpleNamespace(
        canvas=Canvas(), view_scale=2.0,
        settings=AppSettings(illustration_fill_opacity=40),
        polygons=[PolygonRegion("", [(1,2),(3,2),(3,4),(1,4)])],
        _polygon_canvas_items={0:{"polygon":8}},
    )
    owner.__dict__["_pc_alpha_polygon_records"]={8:{"image_item":9,"photo":None}}
    fill.refresh_alpha_polygon_fill(owner, 0)
    assert seen["coords"] == (9,11,12)
    assert seen["lower"] == (9,8)
    assert owner.__dict__["_pc_alpha_polygon_records"][8]["photo"] is not None


def test_settings_schema_owns_illustration_opacity_statically():
    fields = {name for _label, name, _cast in schema.FIELDS}
    assert "illustration_fill_opacity" in fields
    assert "illustration_fill_opacity" not in schema.DISPLAY_FIELDS
    assert "illustration_fill_opacity" in schema.ILLUSTRATION_APPEARANCE_FIELDS
    assert schema.SETTING_UNITS["illustration_fill_opacity"] == "%"
    assert schema.SETTING_SPIN["illustration_fill_opacity"] == (0.0,100.0,5.0)
    assert "PPP 区域坐标" in schema.SETTING_HELP["illustration_fill_opacity"]


def test_app_source_uses_direct_static_polygon_opacity_path():
    root = Path(__file__).resolve().parents[1]
    source = (root / "src/picture_capture/app.py").read_text(encoding="utf-8")
    render_source = (root / "src/picture_capture/ui/main_canvas_render_workflow.py").read_text(encoding="utf-8")
    pointer_source = (root / "src/picture_capture/ui/canvas_pointer_workflow.py").read_text(encoding="utf-8")
    assert "clear_alpha_polygon_records(self)" in render_source
    assert "create_alpha_canvas_polygon(" in render_source
    assert "opacity=self.settings.illustration_fill_opacity" in render_source
    assert "refresh_alpha_polygon_fill(self, region_index)" in pointer_source
    state = (root / "src/picture_capture/ui/quick_state.py").read_text(encoding="utf-8")
    display = (root / "src/picture_capture/ui/compact_display_menu.py").read_text(encoding="utf-8")
    assert '"illustration_fill_opacity": float' in state
    assert 'value(row, "不透明%", "illustration_fill_opacity", 3)' in display


def test_shared_polygon_antialias_matches_legacy_pixels_and_bounds():
    import math
    import random
    from PIL import ImageColor, ImageDraw

    rng = random.Random(2)
    for _ in range(100):
        coordinates = [rng.uniform(-20, 100) for _ in range(2 * rng.randint(3, 10))]
        opacity = rng.uniform(0, 100)
        color = "#%06x" % rng.randrange(0x1000000)
        points = list(zip(coordinates[::2], coordinates[1::2]))
        left = math.floor(min(x for x, y in points)) - 2
        top = math.floor(min(y for x, y in points)) - 2
        size = (math.ceil(max(x for x, y in points)) + 3 - left,
                math.ceil(max(y for x, y in points)) + 3 - top)
        legacy = Image.new("RGBA", (size[0] * 2, size[1] * 2), (0, 0, 0, 0))
        draw = ImageDraw.Draw(legacy)
        try:
            draw.polygon([((x - left) * 2, (y - top) * 2) for x, y in points],
                         fill=(*ImageColor.getrgb(color)[:3], round(opacity * 255 / 100)))
        finally:
            del draw
        try:
            expected = legacy.resize(size, Image.Resampling.LANCZOS)
        finally:
            legacy.close()
        actual, x, y = fill.render_alpha_polygon_overlay(
            coordinates, color=color, opacity=opacity,
        )
        try:
            assert (x, y, actual.size, actual.mode, actual.tobytes()) == (
                left, top, expected.size, expected.mode, expected.tobytes(),
            )
        finally:
            expected.close()
            actual.close()


def test_polygon_tk_copy_closes_private_pixels_on_create_and_refresh(monkeypatch):
    import pytest

    for failure in (False, True):
        for refresh in (False, True):
            image = Image.new("RGBA", (3, 4), (20, 30, 40, 102))
            photo = object()
            old_photo = object()
            monkeypatch.setattr(fill, "render_alpha_polygon_overlay", lambda *a, **k: (image, 3, 4))
            def copy(source):
                assert source is image and source.getpixel((0, 0)) == (20, 30, 40, 102)
                if failure:
                    raise RuntimeError("synthetic Tk copy failure")
                return photo
            monkeypatch.setattr(fill.ImageTk, "PhotoImage", copy)
            owner = SimpleNamespace(
                canvas=SimpleNamespace(
                    create_image=lambda *a, **k: 9, create_polygon=lambda *a, **k: 8,
                    coords=lambda *a: None, itemconfigure=lambda *a, **k: None,
                    tag_lower=lambda *a: None,
                ),
                view_scale=1.0, settings=AppSettings(illustration_fill_opacity=40),
                polygons=[PolygonRegion("", [(1, 2), (3, 2), (3, 4), (1, 4)])],
                _polygon_canvas_items={0: {"polygon": 8}},
            )
            owner._pc_alpha_polygon_records = {8: {"image_item": 9, "photo": old_photo}}
            def invoke():
                if refresh:
                    return fill.refresh_alpha_polygon_fill(owner, 0)
                return fill.create_alpha_canvas_polygon(
                    owner, (1, 2, 3, 2, 3, 4, 1, 4),
                    outline="#000", fill="#ff0", width=2, opacity=40,
                )
            if failure:
                with pytest.raises(RuntimeError, match="synthetic Tk copy failure"):
                    invoke()
            else:
                invoke()
            assert owner._pc_alpha_polygon_records[8]["photo"] is (old_photo if failure else photo)
            with pytest.raises(ValueError):
                image.getpixel((0, 0))


def test_failed_editable_polygon_creation_removes_private_fill_item(monkeypatch):
    import pytest

    deleted = []
    def fail_polygon(*args, **kwargs):
        raise fill.tk.TclError("synthetic polygon failure")
    monkeypatch.setattr(fill.ImageTk, "PhotoImage", lambda image: object())
    owner = SimpleNamespace(canvas=SimpleNamespace(
        create_image=lambda *a, **k: 9,
        create_polygon=fail_polygon,
        delete=deleted.append,
    ))
    with pytest.raises(fill.tk.TclError, match="synthetic polygon failure"):
        fill.create_alpha_canvas_polygon(
            owner, (1, 2, 3, 2, 3, 4), outline="#000", fill="#ff0",
            width=2, opacity=40,
        )
    assert deleted == [9]
    assert not getattr(owner, "_pc_alpha_polygon_records", {})


def test_refresh_retains_photo_according_to_tk_image_assignment(monkeypatch):
    for failed_step in ("coords", "itemconfigure", "tag_lower"):
        old_photo, new_photo = object(), object()
        record = {"image_item": 9, "photo": old_photo}

        def fail(*args, **kwargs):
            raise fill.tk.TclError("synthetic canvas failure")

        def ok(*args, **kwargs):
            pass

        canvas = SimpleNamespace(**{
            name: fail if name == failed_step else ok
            for name in ("coords", "itemconfigure", "tag_lower")
        })
        monkeypatch.setattr(fill.ImageTk, "PhotoImage", lambda image: new_photo)
        owner = SimpleNamespace(
            canvas=canvas, view_scale=1.0, settings=AppSettings(),
            polygons=[PolygonRegion("", [(1, 2), (3, 2), (3, 4)])],
            _polygon_canvas_items={0: {"polygon": 8}},
            _pc_alpha_polygon_records={8: record},
        )
        fill.refresh_alpha_polygon_fill(owner, 0)
        assert record["photo"] is (new_photo if failed_step == "tag_lower" else old_photo)
