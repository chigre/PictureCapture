"""Auxiliary drag uses native local geometry only in safe editor-free views."""
from types import SimpleNamespace as NS
import tkinter as tk
import weakref
import pytest

from picture_capture.crop.auxiliary_lines import AuxiliaryLine, AuxiliaryLineEdits
from picture_capture.ui import auxiliary_line_controller as owner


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


def build(root, monkeypatch, rotated=False):
    canvas = tk.Canvas(root)
    geometry = NS(
        column_starts=[10, 110], column_widths=[100, 300],
        source_to_canonical=(lambda x,y: (y, 500-x)) if rotated else (lambda x,y: (x,y)),
        canonical_to_source=(lambda x,y: (500-y,x)) if rotated else (lambda x,y: (x,y)),
    )
    monkeypatch.setattr(owner, "column_index_for_click",
                        lambda x, g, y: int(g.source_to_canonical(x,y)[0] >= 110))
    app = NS(canvas=canvas, project=object(), current_page="page.png", image=NS(height=500),
             view_scale=1.25, settings=NS(column_width=100, right_ratio=80, ocr_language="eng"),
             _auxiliary_edits=AuxiliaryLineEdits([AuxiliaryLine(10,20), AuxiliaryLine(110,40)]),
             _auxiliary_drag=None, auxiliary_mode_var=NS(get=lambda: True),
             _preprocess_mode_active=lambda: False, _get_cached_display_geometry=lambda: geometry,
             overlay_widgets=[], entry_editor_bindings=[], polygon_label_bindings=[],
             review_window=None, _attach_tooltip=lambda *_: None, status_var=NS(set=lambda *_: None))
    ctrl = owner.AuxiliaryLineController(app)
    # Patch descriptors on the class. Restoring a bound method onto the
    # instance creates another artificial controller → method → self cycle.
    monkeypatch.setattr(owner.AuxiliaryLineController, "_nearest", lambda *_: 0)
    monkeypatch.setattr(owner.AuxiliaryLineController, "_source_line", lambda _, x,y: AuxiliaryLine(x,y))
    # The mock app owns the redraw callback; do not give that callback a
    # second strong reference back to the controller and its native Tk root.
    controller_ref = weakref.ref(ctrl)
    def redraw():
        controller = controller_ref()
        scene = controller.app
        scene.canvas.delete("all")
        for widget in scene.overlay_widgets:
            widget.destroy()
        scene.overlay_widgets.clear()
        controller.redraw()
    app.redraw = redraw
    app.redraw()
    ctrl.click(10,20)
    return app,ctrl


def snapshot(app):
    return [(app.canvas.type(i), app.canvas.coords(i)) for i in app.canvas.find_withtag("auxiliary-overlay")], list(app._auxiliary_delete_hitboxes)


@pytest.mark.parametrize("rotated", [False, True])
def test_local_drag_matches_rebuild_and_retains_widgets(root, monkeypatch, rotated):
    app, ctrl = build(root, monkeypatch, rotated)
    ids = app.canvas.find_withtag("auxiliary-overlay")
    buttons = tuple(app.overlay_widgets)
    for x,y in [(10,30), (110,100), (10,490), (110,1)]:
        ctrl.drag(x,y)
        assert app.canvas.find_withtag("auxiliary-overlay") == ids
        assert tuple(app.overlay_widgets) == buttons
        assert app._auxiliary_edits.lines[0] == AuxiliaryLine(10,20)
        actual = snapshot(app)
        app.redraw()
        assert snapshot(app) == actual
        ids = app.canvas.find_withtag("auxiliary-overlay")
        buttons = tuple(app.overlay_widgets)


@pytest.mark.parametrize("reason", ["review","editor","polygon_label","crop","ocr","layout","scale","geometry","deleted","foreign","window"])
def test_local_drag_falls_back_for_changed_layer_or_editor(root, monkeypatch, reason):
    app, ctrl = build(root, monkeypatch)
    ids = app.canvas.find_withtag("auxiliary-overlay")
    if reason == "review":
        app.review_window = object()
    elif reason == "editor":
        app.entry_editor_bindings = [object()]
    elif reason == "polygon_label":
        app.polygon_label_bindings = [object()]
    elif reason in ("crop","ocr","layout"):
        setattr(app, {"crop":"crop_preview_var","ocr":"ocr_crop_preview_var",
                      "layout":"_layout_visualization_var"}[reason], NS(get=lambda: True))
    elif reason == "scale":
        app.view_scale = .8
    elif reason == "geometry":
        g = app._get_cached_display_geometry()
        app._get_cached_display_geometry = lambda: NS(**vars(g))
    elif reason == "deleted":
        app.canvas.delete(ids[0])
    elif reason == "foreign":
        app.canvas.create_line(0,0,1,1,tags=("auxiliary-overlay",))
    else:
        app.canvas.itemconfigure(ids[2], window="")
    monkeypatch.setattr(owner, "stage_main_only_editor_draft_for_view", lambda _: True)
    calls = []
    redraw = app.redraw
    app.redraw = lambda: (calls.append(True), redraw())
    ctrl.drag(10,50)
    assert calls == [True]
    assert not set(ids) & set(app.canvas.find_withtag("auxiliary-overlay"))
    assert app._auxiliary_edits.lines[0] == AuxiliaryLine(10,20)


def test_destroyed_scene_releases_native_root_without_cyclic_gc(create_native_tk, monkeypatch):
    """A closed synthetic scene must not leave Tcl to a later batch worker."""
    import gc

    def closed_scene():
        window = create_native_tk()
        window.withdraw()
        try:
            with monkeypatch.context() as patch:
                app, ctrl = build(window, patch)
                refs = tuple(weakref.ref(obj) for obj in (window, app.canvas, ctrl))
        finally:
            window.destroy()
        return refs

    enabled = gc.isenabled()
    gc.disable()
    try:
        refs = closed_scene()
        assert [ref() is None for ref in refs] == [True, True, True]
    finally:
        if enabled:
            gc.enable()
