from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
import pytest

from picture_capture.ui.controllers.canvas import CanvasController


ROOT = Path(__file__).resolve().parents[1]


class _Var:
    def __init__(self, value=None) -> None:
        self.value = value

    def get(self):
        return self.value

    def set(self, value) -> None:
        self.value = value


class _Canvas:
    def __init__(self) -> None:
        self.xscroll: list[tuple[int, str]] = []
        self.yscroll: list[tuple[int, str]] = []
        self.xmoves: list[float] = []
        self.ymoves: list[float] = []
        self.deleted: list[str] = []
        self.rectangles: list[tuple[tuple, dict]] = []
        self.lines: list[tuple[tuple, dict]] = []
        self.texts: list[tuple[tuple, dict]] = []
        self.raised: list[str] = []

    def winfo_width(self) -> int:
        return 1024

    def winfo_height(self) -> int:
        return 824

    def xview_scroll(self, amount: int, units: str) -> None:
        self.xscroll.append((amount, units))

    def yview_scroll(self, amount: int, units: str) -> None:
        self.yscroll.append((amount, units))

    def xview_moveto(self, value: float) -> None:
        self.xmoves.append(value)

    def yview_moveto(self, value: float) -> None:
        self.ymoves.append(value)

    def canvasx(self, value: float) -> float:
        return value + 10

    def canvasy(self, value: float) -> float:
        return value + 20

    def delete(self, tag: str) -> None:
        self.deleted.append(tag)

    def create_rectangle(self, *args, **kwargs):
        self.rectangles.append((args, kwargs))
        return len(self.rectangles)

    def create_line(self, *args, **kwargs):
        self.lines.append((args, kwargs))
        return len(self.lines)

    def create_text(self, *args, **kwargs):
        self.texts.append((args, kwargs))
        return len(self.texts)

    def tag_raise(self, tag: str) -> None:
        self.raised.append(tag)


class _Popup:
    def __init__(self) -> None:
        self.destroyed = False

    def destroy(self) -> None:
        self.destroyed = True


class _App:
    def __init__(self) -> None:
        self.binary_preview_var = _Var(False)
        self.hide_var = _Var(False)
        self.crop_preview_var = _Var(False)
        self.display_mode_var = _Var("原图+标注")
        self.status_var = _Var("")
        self.cursor_status_var = _Var("")
        self.view_zoom_var = _Var("100%")
        self.quick_bool_vars = {"show_rulers": _Var(True)}
        self.settings = SimpleNamespace(show_rulers=True, ruler_color="#1976d2")
        self.appearance_mode = "light"
        self._main_ui_colors = {}
        self._display_mode_syncing = False
        self._section_editing = False
        self._preprocess_active = False
        self._ruler_hint = None
        self.cursor_canvas_xy = None
        self.entries = [object(), object()]
        self.photo = object()
        self._display_photo_cache_key = ("cached",)
        self.view_scale = 1.0
        self.image = SimpleNamespace(width=1000, height=2000)
        self.canvas = _Canvas()
        self.redraw_calls = 0
        self.idle_status_calls = 0
        self.update_idle_calls = 0

    def redraw(self) -> None:
        self.redraw_calls += 1

    def _set_idle_cursor_status(self) -> None:
        self.idle_status_calls += 1

    def _hide_ruler_hint(self) -> None:
        CanvasController(self).hide_ruler_hint()

    def _update_view_zoom_label(self) -> None:
        self.view_zoom_var.set(f"{round(self.view_scale * 100):d}%")

    def _preprocess_mode_active(self) -> bool:
        return self._preprocess_active

    def update_idletasks(self) -> None:
        self.update_idle_calls += 1


def test_display_mode_mapping_and_apply_preserve_existing_semantics() -> None:
    app = _App()
    controller = CanvasController(app)

    assert controller.display_mode_from_flags() == "原图+标注"
    app.binary_preview_var.set(True)
    assert controller.display_mode_from_flags() == "二值+标注"
    app.hide_var.set(True)
    assert controller.display_mode_from_flags() == "仅二值"
    app.binary_preview_var.set(False)
    assert controller.display_mode_from_flags() == "仅原图"
    app.crop_preview_var.set(True)
    assert controller.display_mode_from_flags() == "切图预览"

    app.display_mode_var.set("二值+标注")
    app.crop_preview_var.set(False)
    app.hide_var.set(True)
    controller.apply_display_mode()
    assert app.binary_preview_var.get() is True
    assert app.hide_var.get() is False
    assert app.crop_preview_var.get() is False
    assert app.photo is None
    assert app._display_photo_cache_key is None
    assert app.redraw_calls == 1
    assert app._display_mode_syncing is False


def test_preview_toggles_keep_modes_exclusive_and_invalidate_only_when_needed() -> None:
    app = _App()
    controller = CanvasController(app)

    controller.toggle_binary_preview()
    assert app.photo is None
    assert app._display_photo_cache_key is None
    assert app.display_mode_var.get() == "原图+标注"

    app.photo = object()
    app._display_photo_cache_key = ("cached",)
    app.hide_var.set(True)
    app.crop_preview_var.set(True)
    controller.toggle_hide_overlays()
    assert app.crop_preview_var.get() is False
    assert app.display_mode_var.get() == "仅原图"
    assert app.photo is not None

    app.binary_preview_var.set(True)
    app.crop_preview_var.set(True)
    controller.toggle_crop_preview()
    assert app.binary_preview_var.get() is False
    assert app.hide_var.get() is False
    assert app.photo is None
    assert app._display_photo_cache_key is None
    assert app.display_mode_var.get() == "切图预览"
    assert "切图预览" in app.status_var.get()


def test_ruler_visibility_drawing_and_hit_testing_preserve_page_edge_semantics() -> None:
    app = _App()
    controller = CanvasController(app)

    assert controller.rulers_visible() is True
    controller.draw_percentage_rulers()
    assert len(app.canvas.rectangles) == 3
    assert any(call[1].get("tags") == ("ruler-margin",) for call in app.canvas.rectangles)
    assert any("measurement-ruler" in call[1].get("tags", ()) for call in app.canvas.lines)
    assert any(call[1].get("text") == "50" for call in app.canvas.texts)

    assert controller.ruler_hit_id(0, 500) == "left"
    assert controller.ruler_hit_id(999, 500) == "right"
    assert controller.ruler_hit_id(500, 0) == "top"
    assert controller.ruler_hit_id(500, 1999) == "bottom"
    assert controller.ruler_hit_id(500, 500) is None

    app.hide_var.set(True)
    assert controller.rulers_visible() is True
    assert controller.ruler_hit_id(0, 0) in {"left", "top"}


def test_ruler_hint_hide_and_cursor_guides_keep_cleanup_contracts() -> None:
    app = _App()
    controller = CanvasController(app)

    popup = _Popup()
    app._ruler_hint = popup
    controller.hide_ruler_hint()
    assert popup.destroyed is True
    assert app._ruler_hint is None

    controller.draw_cursor_guides(200, 300)
    assert app.canvas.deleted[-1] == "cursor-guide"
    assert len(app.canvas.lines) == 2
    assert app.canvas.raised[-1] == "cursor-guide"

    before = len(app.canvas.lines)
    app._section_editing = True
    controller.draw_cursor_guides(200, 300)
    assert len(app.canvas.lines) == before

    app._section_editing = False
    app.cursor_canvas_xy = (10.0, 20.0)
    controller.canvas_leave(None)
    assert app.cursor_canvas_xy is None
    assert app.canvas.deleted[-1] == "cursor-guide"
    assert app.idle_status_calls == 1


def test_idle_cursor_status_keeps_normal_and_preprocess_wording() -> None:
    app = _App()
    controller = CanvasController(app)

    app.view_scale = 1.25
    controller.set_idle_cursor_status()
    assert app.cursor_status_var.get() == "坐标：—｜缩放 125%｜词条 2"

    app._preprocess_active = True
    controller.set_idle_cursor_status()
    assert app.cursor_status_var.get() == "坐标：—｜预处理预览｜缩放 125%"


def test_zoom_text_and_fit_operations_preserve_clamps_and_view_reset() -> None:
    app = _App()
    controller = CanvasController(app)

    controller.zoom(10.0)
    assert app.view_scale == 3.0
    assert app.view_zoom_var.get() == "300%"
    assert app.redraw_calls == 1
    assert app.idle_status_calls == 1

    app.view_zoom_var.set("1%")
    controller.apply_view_zoom_text()
    assert app.view_scale == 0.08
    assert app.view_zoom_var.get() == "8%"

    app.view_zoom_var.set("n/a")
    redraw_before = app.redraw_calls
    controller.apply_view_zoom_text()
    assert app.redraw_calls == redraw_before
    assert app.view_zoom_var.get() == "8%"

    controller.fit_page_width()
    # A 1024px viewport displays a 1000px image at 102.4%.
    assert app.view_scale == 1.024
    assert app.canvas.xmoves == [0.0]

    controller.fit_page_height()
    assert app.view_scale == 0.412
    assert app.canvas.ymoves == [0.0]
    assert app.update_idle_calls == 2


def test_canvas_scroll_and_coordinate_mapping_remain_compatible() -> None:
    app = _App()
    app.view_scale = 2.0
    controller = CanvasController(app)

    assert controller.canvas_mousewheel(SimpleNamespace(delta=120)) == "break"
    assert app.canvas.yscroll[-1] == (-3, "units")
    assert controller.canvas_shift_mousewheel(SimpleNamespace(delta=-120)) == "break"
    assert app.canvas.xscroll[-1] == (3, "units")

    assert controller.canvas_linux_mousewheel(SimpleNamespace(state=0), 1) == "break"
    assert app.canvas.yscroll[-1] == (3, "units")
    assert controller.canvas_linux_mousewheel(SimpleNamespace(state=0x0001), -1) == "break"
    assert app.canvas.xscroll[-1] == (-3, "units")

    assert controller.original_xy(SimpleNamespace(x=30, y=40)) == (20, 30)
    before = app.view_scale
    assert controller.canvas_ctrl_mousewheel(SimpleNamespace(delta=120)) == "break"
    assert app.view_scale > before


def test_canvas_controller_has_no_reverse_dependency_on_app_module() -> None:
    path = ROOT / "src/picture_capture/ui/controllers/canvas.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "picture_capture.app" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "picture_capture.app"}


def test_canvas_controller_wiring_keeps_picture_capture_app_compatibility_methods() -> None:
    app = (ROOT / "src/picture_capture/app.py").read_text(encoding="utf-8")
    controller = (ROOT / "src/picture_capture/ui/controllers/canvas.py").read_text(encoding="utf-8")

    imports = app[: app.index("class PictureCaptureApp")]
    assert "CanvasController" in imports
    startup = (ROOT / "src/picture_capture/ui/main_app_initialization.py").read_text(encoding="utf-8")
    assert "_main_app_initialization.initialize_main_app(" in app
    assert "self.canvas_controller = CanvasController(self)" in startup
    assert "def _canvas_controller_for_call(" in app
    assert '"canvas_controller", CanvasController' in app
    assert "_controller_lifecycle.get_or_create_controller(" in app
    assert startup.index("self.canvas_controller = CanvasController(self)") < startup.index("self._build_ui()")

    expected = {
        "_display_mode_from_flags": "display_mode_from_flags",
        "_sync_display_mode_from_flags": "sync_display_mode_from_flags",
        "_apply_display_mode": "apply_display_mode",
        "_toggle_binary_preview": "toggle_binary_preview",
        "_toggle_hide_overlays": "toggle_hide_overlays",
        "_toggle_crop_preview": "toggle_crop_preview",
        "_rulers_visible": "rulers_visible",
        "_draw_percentage_rulers": "draw_percentage_rulers",
        "_ruler_hit_id": "ruler_hit_id",
        "_hide_ruler_hint": "hide_ruler_hint",
        "_show_ruler_hint": "show_ruler_hint",
        "_update_view_zoom_label": "update_view_zoom_label",
        "zoom": "zoom",
        "apply_view_zoom_text": "apply_view_zoom_text",
        "fit_page_width": "fit_page_width",
        "fit_page_height": "fit_page_height",
        "canvas_mousewheel": "canvas_mousewheel",
        "canvas_shift_mousewheel": "canvas_shift_mousewheel",
        "canvas_ctrl_mousewheel": "canvas_ctrl_mousewheel",
        "canvas_linux_mousewheel": "canvas_linux_mousewheel",
        "original_xy": "original_xy",
        "draw_cursor_guides": "draw_cursor_guides",
        "canvas_leave": "canvas_leave",
        "_set_idle_cursor_status": "set_idle_cursor_status",
    }
    for app_method, controller_method in expected.items():
        assert f"def {app_method}(" in app
        assert f"self._canvas_controller_for_call().{controller_method}" in app
        assert f"def {controller_method}(" in controller


def test_fit_width_and_height_use_full_canvas_extent() -> None:
    app = _App()
    controller = CanvasController(app)
    controller.fit_page_width()
    assert app.view_scale == 1.024
    assert app.canvas.xmoves[-1] == 0.0
    controller.fit_page_height()
    assert app.view_scale == 0.412
    assert app.canvas.ymoves[-1] == 0.0


def test_zoom_at_limits_and_same_text_avoid_redundant_redraws():
    app = _App()
    controller = CanvasController(app)
    controller.zoom(10.0)
    assert app.redraw_calls == 1 and app.view_scale == 3.0
    for _ in range(20):
        controller.zoom(1.15)
    assert app.redraw_calls == 1
    app.view_zoom_var.set("300.0%")
    controller.apply_view_zoom_text()
    assert app.view_zoom_var.get() == "300%"
    assert app.redraw_calls == 1
    controller.zoom(0.001)
    assert app.redraw_calls == 2 and app.view_scale == 0.08
    for _ in range(20):
        controller.zoom(0.87)
    assert app.redraw_calls == 2
    assert app.view_zoom_var.get() == "8%"


def test_unchanged_zoom_still_redraws_if_photo_was_invalidated():
    app = _App()
    app.photo = None
    controller = CanvasController(app)
    controller.zoom(1.0)
    assert app.redraw_calls == 1
    controller.apply_view_zoom_text()
    assert app.redraw_calls == 2


def test_cursor_motion_reuses_live_canvas_lines_and_recovers_after_redraw():
    class LiveCanvas(_Canvas):
        def __init__(self):
            super().__init__()
            self.live = {}
            self.updates = []

        def create_line(self, *args, **kwargs):
            item = super().create_line(*args, **kwargs)
            self.live[item] = (args, kwargs)
            return item

        def find_withtag(self, tag):
            return tuple(item for item, (_, kw) in self.live.items()
                         if tag in kw.get("tags", ()))

        def coords(self, item, *args):
            _, kw = self.live[item]
            self.live[item] = (args, kw)
            self.updates.append(item)

        def delete(self, tag):
            super().delete(tag)
            for item in tuple(self.live):
                if tag == "all" or tag in self.live[item][1].get("tags", ()):
                    del self.live[item]

    app = _App()
    app.canvas = LiveCanvas()
    controller = CanvasController(app)
    controller.draw_cursor_guides(10, 20)
    for index in range(1, 101):
        controller.draw_cursor_guides(10 + index, 20 + index)
    assert len(app.canvas.lines) == 2
    assert len(app.canvas.updates) == 200
    assert app.canvas.live[1][0] == (0, 120, 1000, 120)
    assert app.canvas.live[2][0] == (110, 0, 110, 2000)
    app.canvas.delete("all")
    controller.draw_cursor_guides(200, 300)
    assert len(app.canvas.lines) == 4
    assert app.canvas.find_withtag("cursor-guide") == (3, 4)
    app._section_editing = True
    controller.draw_cursor_guides(200, 300)
    assert not app.canvas.live
    app._section_editing = False
    controller.draw_cursor_guides(-1, 0)
    assert not app.canvas.live


def test_percentage_rulers_reuse_same_geometry_and_restore_stacking():
    from picture_capture.ui.controllers.canvas import (
        clear_canvas_for_redraw, discard_percentage_rulers,
    )
    class LiveCanvas(_Canvas):
        def __init__(self):
            super().__init__()
            self.live = {}
            self.serial = 0
            self.coord_calls = []
            self.configure_calls = []

        def _add(self, args, kwargs):
            self.serial += 1
            self.live[self.serial] = (args, kwargs)
            return self.serial

        create_line = lambda self, *a, **k: self._add(a, k)
        create_text = create_line
        create_rectangle = create_line

        def find_withtag(self, tag):
            assert tag == "ruler-margin||measurement-ruler"
            return tuple(i for i, (_, kw) in self.live.items()
                         if set(kw.get("tags", ())) & {"ruler-margin", "measurement-ruler"})

        def delete(self, tag):
            super().delete(tag)
            rulers = set(self.find_withtag("ruler-margin||measurement-ruler"))
            for i in tuple(self.live):
                if (tag == "all" or (tag == "ruler-margin||measurement-ruler" and i in rulers)
                        or (tag == "!(ruler-margin||measurement-ruler)" and i not in rulers)):
                    del self.live[i]

        def coords(self, item, *coords):
            self.coord_calls.append(item)
            _, kw = self.live[item]
            self.live[item] = (coords, kw)

        def itemconfigure(self, tag, **options):
            self.configure_calls.append((tag, options))
            for item, (coords, kw) in tuple(self.live.items()):
                if tag in kw.get("tags", ()):
                    self.live[item] = (coords, {**kw, **options})

        def tag_raise(self, tag):
            super().tag_raise(tag)
            for i in self.find_withtag(tag):
                self.live[i] = self.live.pop(i)

    app = _App()
    app.canvas = LiveCanvas()
    canvas = app.canvas
    controller = CanvasController(app)
    controller.draw_percentage_rulers()
    original = dict(canvas.live)
    assert len(original) == 887
    clear_canvas_for_redraw(app)
    page = canvas.create_rectangle(0, 0, 10, 10, tags=("page",))
    controller.draw_percentage_rulers()
    assert canvas.serial == 888
    assert tuple(canvas.live) == (page, *original)
    assert all(canvas.live[i] == spec for i, spec in original.items())
    clear_canvas_for_redraw(app)
    app.view_scale = 0.5
    controller.draw_percentage_rulers()
    assert tuple(canvas.live) == tuple(original)
    assert canvas.serial == 888
    assert len(canvas.coord_calls) == 887
    assert canvas.configure_calls == []
    app.settings.ruler_color = "#123456"
    controller.draw_percentage_rulers()
    assert canvas.configure_calls == [("measurement-ruler", {"fill": "#123456"})]
    app.appearance_mode = "dark"
    controller.draw_percentage_rulers()
    assert canvas.configure_calls == [
        ("measurement-ruler", {"fill": "#123456"}),
        ("ruler-margin", {"fill": "#20252b"}),
    ]
    assert len(canvas.coord_calls) == 887
    controller.draw_percentage_rulers()
    assert len(canvas.configure_calls) == 2
    assert len(canvas.coord_calls) == 887
    assert tuple(canvas.live) == tuple(original)
    fresh = _App()
    fresh.canvas = LiveCanvas()
    fresh.view_scale = app.view_scale
    fresh.settings.ruler_color = app.settings.ruler_color
    fresh.appearance_mode = app.appearance_mode
    CanvasController(fresh).draw_percentage_rulers()
    assert list(canvas.live.values()) == list(fresh.canvas.live.values())
    # A missing item must force a complete repaint, not a partial ruler.
    canvas.live.pop(next(iter(canvas.live)))
    controller.draw_percentage_rulers()
    assert len(canvas.live) == 887
    assert not set(original) & set(canvas.live)
    # Interrupted update must remove the partial layer and invalidate its key.
    import pytest
    update = canvas.coords
    def fail(*args, **kwargs):
        raise RuntimeError("injected ruler update failure")
    canvas.coords = fail
    app.view_scale = 0.75
    with pytest.raises(RuntimeError, match="injected ruler update failure"):
        controller.draw_percentage_rulers()
    assert not canvas.live and app._pc_ruler_render_key is None
    canvas.coords = update
    controller.draw_percentage_rulers()
    assert len(canvas.live) == 887
    configure = canvas.itemconfigure
    canvas.itemconfigure = fail
    app.settings.ruler_color = "#abcdef"
    with pytest.raises(RuntimeError, match="injected ruler update failure"):
        controller.draw_percentage_rulers()
    assert not canvas.live and app._pc_ruler_render_key is None
    canvas.itemconfigure = configure
    controller.draw_percentage_rulers()
    assert len(canvas.live) == 887
    app.quick_bool_vars["show_rulers"].set(False)
    controller.draw_percentage_rulers()
    assert not canvas.live and app._pc_ruler_render_key is None
    app.quick_bool_vars["show_rulers"].set(True)
    controller.draw_percentage_rulers()
    assert len(canvas.live) == 887
    discard_percentage_rulers(app)
    assert not canvas.live


@pytest.mark.parametrize("op", ["zoom", "fit_page_width", "fit_page_height", "fit_single_column_width"])
@pytest.mark.parametrize("cannot_read", [False, True])
def test_view_scale_repaint_stages_draft_before_mutation(op, cannot_read):
    app = _App()
    app.settings.column_width = 150
    app.settings.gutter = 5
    app.entry_editor_bindings = [(object(), app.entries[0])]
    app.review_window = None
    prior = app.view_scale
    actions = []

    def stage():
        assert app.view_scale == prior
        actions.append("stage")
        if cannot_read:
            raise RuntimeError("input preserved")

    app._sync_entry_editor_texts = stage
    app.redraw = lambda: actions.append("redraw")
    ctrl = CanvasController(app)
    getattr(ctrl, op)(1.15) if op == "zoom" else getattr(ctrl, op)()
    if cannot_read:
        assert actions == ["stage"]
        assert app.view_scale == prior
        assert app.status_var.get() == "input preserved"
    else:
        assert actions == ["stage", "redraw"]
        assert app.view_scale != prior


def test_review_keeps_text_ownership_during_zoom():
    app = _App()
    app.entry_editor_bindings = [(object(), app.entries[0])]
    app.review_window = object()
    app._sync_entry_editor_texts = lambda: pytest.fail("Review owns the current editors")
    CanvasController(app).zoom(1.15)
    assert app.redraw_calls == 1


@pytest.mark.parametrize("cannot_read", [False, True])
def test_display_menu_preserves_drafts_or_leaves_previous_mode(cannot_read):
    app = _App()
    app.review_window = None
    app.entry_editor_bindings = [(object(), app.entries[0])]
    app.display_mode_var.set("仅原图")
    actions = []

    def stage():
        assert not app.hide_var.get()
        actions.append("stage")
        if cannot_read:
            raise RuntimeError("input preserved")

    app._sync_entry_editor_texts = stage
    app.redraw = lambda: actions.append("redraw")
    CanvasController(app).apply_display_mode()
    assert actions == (["stage"] if cannot_read else ["stage", "redraw"])
    assert app.hide_var.get() is not cannot_read
    assert app.display_mode_var.get() == ("原图+标注" if cannot_read else "仅原图")


@pytest.mark.parametrize("cannot_read", [False, True])
def test_hide_checkbox_preserves_text_before_destroying_overlays(cannot_read):
    app = _App()
    app.hide_var.set(True)  # Tk checkbutton has already flipped this.
    app.entry_editor_bindings = [(object(), app.entries[0])]
    app.review_window = None
    actions = []

    def stage():
        actions.append("stage")
        if cannot_read:
            raise RuntimeError("input preserved")

    app._sync_entry_editor_texts = stage
    app.redraw = lambda: actions.append("redraw")
    CanvasController(app).toggle_hide_overlays()
    assert actions == (["stage"] if cannot_read else ["stage", "redraw"])
    assert app.hide_var.get() is not cannot_read


def test_fit_preserves_scroll_reset_without_repainting_already_fitted_page():
    app = _App()
    controller = CanvasController(app)
    app.view_scale = 1.024
    controller.fit_page_width()
    assert app.redraw_calls == 0
    assert app.canvas.xmoves == [0.0]
    app.view_scale = 0.412
    controller.fit_page_height()
    assert app.redraw_calls == 0
    assert app.canvas.ymoves == [0.0]
    # Missing photo is an invalidated display, not a cache hit.
    app.photo = None
    controller.fit_page_height()
    assert app.redraw_calls == 1
