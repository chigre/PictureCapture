"""Native REF and SECTION drag previews reuse only live owned Canvas items."""
from types import SimpleNamespace as NS
import tkinter as tk

import pytest

from picture_capture.ui.ref_box_controller import RefBoxController
from picture_capture.ui.main_canvas_render_workflow import _draw_page_sections


@pytest.fixture
def root():
    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    window.withdraw()
    try:
        yield window
    finally:
        window.destroy()


def test_ref_drag_reuses_rectangle_and_recovers_after_redraw(root):
    canvas = tk.Canvas(root)
    controller = RefBoxController(NS(canvas=canvas, view_scale=1.5))
    controller.drag_box = NS(x=10, y=20, w=30, h=40)
    controller._preview_drag()
    item, = canvas.find_withtag("ref-drag")
    for i in range(100):
        controller.drag_box = NS(x=i, y=i+1, w=30, h=40)
        controller._preview_drag()
        assert canvas.find_withtag("ref-drag") == (item,)
        assert canvas.coords(item) == [i*1.5, (i+1)*1.5, (i+30)*1.5, (i+41)*1.5]
    canvas.create_line(0, 0, 20, 20)
    controller._preview_drag()
    assert canvas.find_all()[-1] == item
    canvas.delete("all")
    controller._preview_drag()
    replacement, = canvas.find_withtag("ref-drag")
    assert replacement != item
    assert canvas.itemcget(replacement, "outline") == "#1565c0"
    canvas.create_line(0, 0, 1, 1, tags=("ref-drag",))
    controller._preview_drag()
    item, = canvas.find_withtag("ref-drag")
    assert canvas.type(item) == "rectangle"
    assert item != replacement
    canvas.delete("ref-drag")
    foreign = canvas.create_rectangle(1, 2, 3, 4, outline="red", tags=("ref-drag",))
    controller._preview_drag()
    item, = canvas.find_withtag("ref-drag")
    assert item != foreign
    assert canvas.itemcget(item, "outline") == "#1565c0"
    controller.cancel_drag()
    assert not canvas.find_withtag("ref-drag")
    assert controller.drag_box is None and controller._drag_preview_item is None


def test_ref_hover_skips_unchanged_native_cursor_but_repairs_external_change(root, monkeypatch):
    canvas = tk.Canvas(root, cursor="arrow")
    controller = RefBoxController(NS(canvas=canvas, view_scale=1))
    controller.capture_sample = True
    native = canvas.configure
    writes = []

    def configure(**kwargs):
        writes.append(kwargs)
        return native(**kwargs)

    monkeypatch.setattr(canvas, "configure", configure)
    for _ in range(50):
        controller.hover(10, 20)
    assert canvas.cget("cursor") == "crosshair"
    assert writes == [{"cursor": "crosshair"}]
    native(cursor="arrow")
    controller.hover(10, 20)
    assert writes == [{"cursor": "crosshair"}] * 2


def test_ref_alternate_canvas_retains_delete_create_contract():
    calls = []
    canvas = NS(delete=lambda tag: calls.append(("delete", tag)),
                create_rectangle=lambda *args, **kw: calls.append(("rectangle", args, kw)))
    controller = RefBoxController(NS(canvas=canvas, view_scale=2))
    controller.drag_box = NS(x=2, y=4, w=6, h=8)
    controller._preview_drag()
    controller._preview_drag()
    assert calls[0] == calls[2] == ("delete", "ref-drag")
    assert calls[1] == calls[3]
    assert calls[1][1] == (4, 8, 16, 24)
    controller.cancel_drag()
    assert calls[-1] == ("delete", "ref-drag")


def geometry(rotated):
    return NS(
        transform=NS(canonical_size=lambda size: size[::-1] if rotated else size),
        canonical_to_source=(lambda u, v: (v, 2200-u)) if rotated else (lambda u, v: (u, v)),
    )


def app_for(canvas, scale=1.0, editing=True):
    return NS(canvas=canvas, image=NS(size=(1600, 2200)), view_scale=scale,
              page_sections=[NS(top_v=i*200, bottom_v=i*200+180) for i in range(10)],
              settings=NS(show_page_sections=True, page_section_color="#1976d2",
                          page_section_width=2), _section_editing=editing)


def deps():
    return NS(tk=tk, parameter_scale=lambda *_: 1,
              scaled_overlay_line_width=lambda width, scale: max(1, round(width*scale)))


def layer(canvas):
    return [
        (canvas.type(i), tuple(canvas.coords(i)), canvas.bbox(i),
         canvas.itemcget(i, "fill"), canvas.gettags(i),
         canvas.itemcget(i, "text") if canvas.type(i) == "text" else "")
        for i in canvas.find_withtag("page-section-overlay")
    ]


@pytest.mark.parametrize("rotated", [False, True])
@pytest.mark.parametrize("scale", [0.2, 0.65, 1.0, 2.5])
def test_section_native_edit_matches_rebuild_and_keeps_item_identity(root, rotated, scale):
    native, reference = app_for(tk.Canvas(root), scale), app_for(tk.Canvas(root), scale, editing=False)
    g = geometry(rotated)
    d = deps()
    _draw_page_sections(native, d, g)
    ids = native.canvas.find_withtag("page-section-overlay")
    assert len(ids) == 40
    for i in range(20):
        native.page_sections[3] = reference.page_sections[3] = NS(top_v=600+i, bottom_v=780-i)
        _draw_page_sections(native, d, g)
        _draw_page_sections(reference, d, g)
        assert native.canvas.find_withtag("page-section-overlay") == ids
        assert layer(native.canvas) == layer(reference.canvas)
    native.canvas.create_line(1, 2, 3, 4)
    _draw_page_sections(native, d, g)
    assert native.canvas.find_all()[-40:] == ids


@pytest.mark.parametrize("damage", ["delete", "foreign", "style", "scale", "count", "tcl_error"])
def test_section_native_edit_rebuilds_after_layer_change(root, monkeypatch, damage):
    native, reference = app_for(tk.Canvas(root)), app_for(tk.Canvas(root), editing=False)
    g = geometry(False)
    d = deps()
    _draw_page_sections(native, d, g)
    ids = native.canvas.find_withtag("page-section-overlay")
    if damage == "delete":
        native.canvas.delete(ids[0])
    elif damage == "foreign":
        native.canvas.create_line(1, 2, 3, 4, tags=("page-section-overlay",))
    elif damage == "style":
        native.settings.page_section_color = reference.settings.page_section_color = "#123456"
    elif damage == "scale":
        native.view_scale = reference.view_scale = 0.5
    elif damage == "count":
        native.page_sections.pop()
        reference.page_sections.pop()
    elif damage == "tcl_error":
        coords = native.canvas.coords
        failed = False

        def fail_once(item, *args):
            nonlocal failed
            if args and not failed:
                failed = True
                raise tk.TclError("injected drag coordinate error")
            return coords(item, *args)

        monkeypatch.setattr(native.canvas, "coords", fail_once)
    native.page_sections[3] = reference.page_sections[3] = NS(top_v=605, bottom_v=777)
    _draw_page_sections(native, d, g)
    _draw_page_sections(reference, d, g)
    assert layer(native.canvas) == layer(reference.canvas)
    assert not set(ids) & set(native.canvas.find_withtag("page-section-overlay"))
    native.page_sections.clear()
    _draw_page_sections(native, d, g)
    assert not native.canvas.find_withtag("page-section-overlay")
    assert "_pc_section_render_state" not in vars(native)
