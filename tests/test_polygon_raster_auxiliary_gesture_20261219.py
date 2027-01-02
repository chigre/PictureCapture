"""Native polygon raster reuse and exact auxiliary gesture ownership."""
from types import SimpleNamespace as NS
import tkinter as tk
import pytest
from PIL import ImageTk

from picture_capture.illustration import fill_opacity as fill
from picture_capture.ui import auxiliary_line_controller as aux
from picture_capture.crop.auxiliary_lines import AuxiliaryLine, AuxiliaryLineEdits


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


def polygon_owner(root):
    canvas = tk.Canvas(root)
    region = NS(points=[(0, 0), (100, 0), (100, 80), (0, 80)])
    owner = NS(canvas=canvas, view_scale=1, polygons=[region],
               settings=NS(illustration_fill_color="#ffe66d", illustration_fill_opacity=40))
    item = fill.create_alpha_canvas_polygon(
        owner, [v for point in region.points for v in point],
        outline="#000", fill="#ffe66d", width=2, opacity=40,
    )
    owner._polygon_canvas_items = {0: {"polygon": item}}
    return owner, owner._pc_alpha_polygon_records[item]


def test_integer_translations_reuse_native_polygon_photo(root):
    owner, record = polygon_owner(root)
    original = record["photo"]
    for offset in range(1, 50):
        owner.polygons[0].points = [(offset, offset), (100+offset, offset),
                                    (100+offset, 80+offset), (offset, 80+offset)]
        fill.refresh_alpha_polygon_fill(owner, 0)
        assert record["photo"] is original
        values = [v for point in owner.polygons[0].points for v in point]
        image, left, top = fill.render_alpha_polygon_overlay(values, color="#ffe66d", opacity=40)
        with image:
            reference = ImageTk.PhotoImage(image)
            with ImageTk.getimage(reference) as expected, ImageTk.getimage(original) as actual:
                assert actual.tobytes() == expected.tobytes()
        assert owner.canvas.coords(record["image_item"]) == [left, top]


@pytest.mark.parametrize("change", ["shape", "fraction", "color", "opacity", "foreign_image"])
def test_changed_polygon_raster_or_assignment_rebuilds(root, change):
    owner, record = polygon_owner(root)
    original = record["photo"]
    if change == "shape":
        owner.polygons[0].points[1] = (105, 0)
    elif change == "fraction":
        owner.polygons[0].points = [(x+0.25, y+0.25) for x, y in owner.polygons[0].points]
    elif change == "color":
        owner.settings.illustration_fill_color = "#123456"
    elif change == "opacity":
        owner.settings.illustration_fill_opacity = 65
    else:
        owner.canvas.itemconfigure(record["image_item"], image="")
    fill.refresh_alpha_polygon_fill(owner, 0)
    assert record["photo"] is not original
    assert owner.canvas.itemcget(record["image_item"], "image") == str(record["photo"])
    fill.refresh_alpha_polygon_fill(owner, 0)
    assert owner.canvas.itemcget(record["image_item"], "image") == str(record["photo"])


def gesture(monkeypatch):
    first, second = AuxiliaryLine(10, 20), AuxiliaryLine(10, 60)
    saves, notices, repaints = [], [], []
    app = NS(project=object(), current_page="page.png", image=object(),
             _auxiliary_edits=AuxiliaryLineEdits([first, second]), _auxiliary_drag=None,
             status_var=NS(set=notices.append), redraw=lambda: repaints.append(True))
    controller = aux.AuxiliaryLineController(app)
    monkeypatch.setattr(controller, "_nearest", lambda *_: 0)
    monkeypatch.setattr(controller, "_source_line", lambda x,y: AuxiliaryLine(10, y))
    monkeypatch.setattr(aux, "publish_auxiliary_edit",
                        lambda page, rows, expected: saves.append(list(rows)) or b"saved")
    controller.click(10, 20)
    controller.drag(10, 30)
    return app, controller, first, second, saves, notices, repaints


@pytest.mark.parametrize("changed", ["reorder", "replace_row", "replace_list", "replace_edits",
                                      "project", "page", "image"])
@pytest.mark.parametrize("event", ["drag", "release"])
def test_stale_auxiliary_gesture_cannot_publish_wrong_row(monkeypatch, changed, event):
    app, controller, first, second, saves, notices, repaints = gesture(monkeypatch)
    if changed == "reorder":
        app._auxiliary_edits.lines.reverse()
    elif changed == "replace_row":
        app._auxiliary_edits.lines[0] = AuxiliaryLine(10, 20)
    elif changed == "replace_list":
        app._auxiliary_edits.lines = list(app._auxiliary_edits.lines)
    elif changed == "replace_edits":
        app._auxiliary_edits = AuxiliaryLineEdits([first, second])
    elif changed == "project":
        app.project = object()
    elif changed == "page":
        app.current_page = "other.png"
    else:
        app.image = object()
    rows = tuple(app._auxiliary_edits.lines)
    before = len(repaints)
    if event == "drag":
        controller.drag(10, 40)
    else:
        controller.release()
    assert app._auxiliary_drag is None
    assert controller._drag_owner is None
    assert not saves and all(a is b for a,b in zip(rows, app._auxiliary_edits.lines))
    assert "未保存" in notices[-1]
    if changed in {"project", "page", "image"}:
        assert len(repaints) == before


def test_valid_auxiliary_drag_and_undo_remain_disk_first(monkeypatch):
    app, controller, first, second, saves, _, _ = gesture(monkeypatch)
    assert app._auxiliary_edits.lines == [first, second]
    controller.release()
    assert saves == [[AuxiliaryLine(10,30), second]]
    assert app._auxiliary_edits.lines == saves[-1]
    assert controller._drag_owner is None and app._auxiliary_drag is None
    app.auxiliary_mode_var = NS(get=lambda: True)
    controller.undo()
    assert saves[-1] == [first, second]


def test_independent_auxiliary_edit_retires_drag(monkeypatch):
    app, controller, first, second, saves, _, _ = gesture(monkeypatch)
    controller.delete_index(0)
    assert saves == [[second]]
    assert app._auxiliary_drag is None and controller._drag_owner is None
    controller.release()
    assert saves == [[second]]


@pytest.mark.parametrize("event", ["drag", "release"])
def test_unowned_auxiliary_index_is_rejected_without_publication(monkeypatch, event):
    app, controller, first, second, saves, notices, repaints = gesture(monkeypatch)
    # A bare index cannot stand in for the click-time page/marker witness.
    controller._drag_owner = None
    app._auxiliary_drag = (0, AuxiliaryLine(10, 99))
    before = len(repaints)
    if event == "drag":
        controller.drag(10, 100)
    else:
        controller.release()
    assert not saves
    assert app._auxiliary_edits.lines == [first, second]
    assert app._auxiliary_drag is None and controller._drag_owner is None
    assert len(repaints) == before
    assert "未保存" in notices[-1]
