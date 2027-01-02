"""Retain a proven plain main-canvas entry layer for a single manual addition.

The canonical redraw is still the owner for all other view changes. The
receipt is page-local and is discarded before every full paint. No model,
save, crop, or Review transaction is performed by this display-only helper.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import tkinter as tk
import weakref

from ..models import resolve_wordslist_path
from ..processing import parameter_scale
from .compat import font_inventory_scope
from .main_entry_actions import candidate_render_scope, wordlist_render_scope
from .widgets.vertical_word import VerticalWordText

_RECEIPT = "_pc_plain_marker_layer"
_MIN_ROWS = 8


@dataclass(frozen=True)
class _Layer:
    context: tuple
    geometry: object
    image_ref: object
    photo_ref: object
    rows: tuple
    items: tuple
    widgets: tuple
    row_geometry: tuple


def invalidate_plain_marker_layer(app):
    vars(app).pop(_RECEIPT, None)


def _plain_view(app):
    state = vars(app)
    if (type(state.get("canvas")) is not tk.Canvas
            or state.get("review_window") is not None
            or state.get("_batch_active", False)
            or state.get("_batch_finishing", False)
            or state.get("_ui_close_requested", False)
            or state.get("_section_editing", False)
            or state.get("_line_edit_locked", False)
            or state.get("_review_entry_highlight_target") is not None
            or state.get("page_sections") or state.get("polygons")
            or state.get("new_polygon") or state.get("ocr_review_candidates")
            or state.get("candidate_check_vars") or state.get("polygon_label_bindings")):
        return False
    if (app.image is None or app.project is None or app.current_page is None
            or app._preprocess_mode_active()
            or app.ref_box_controller.pointer_active
            or app.ref_box_controller.boxes
            or app._auxiliary_edits.lines
            or not app.settings.show_main_entry_labels):
        return False
    for name in ("hide_var", "crop_preview_var", "ocr_crop_preview_var",
                 "_layout_visualization_var", "_large_head_visualization_var",
                 "auxiliary_mode_var", "polygon_draw_var"):
        flag = state.get(name)
        if flag is not None and flag.get():
            return False
    return app._foreground_batch_state(app.current_index) != "processing"


def _context(app):
    # Settings is a mutable slotted dataclass. Compare the entire snapshot
    # instead of maintaining a second hand-written list of visual settings.
    # Membership sets are replaced, not mutated, by the project-word owners.
    return (
        id(app.project), app.current_page, app.current_index,
        id(app.image), id(app.photo), app.view_scale, app.appearance_mode,
        app._display_photo_cache_key, app._display_geometry_cache_key,
        str(app.canvas.cget("scrollregion")),
        asdict(app.settings),
        tuple((key, var.get()) for key, var in app.quick_bool_vars.items()),
        id(app._project_words),
        resolve_wordslist_path(app.project.root, app.settings.wordslist_path).is_file(),
    )


def _row(app, entry):
    return (id(entry), entry.word, entry.x, entry.y, entry.confidence, entry.candidate_id,
            bool(entry.word and entry.word in app._project_words))


def _items_without_cursor(canvas):
    cursor = set(canvas.find_withtag("cursor-guide"))
    return tuple(item for item in canvas.find_all() if item not in cursor)


def _row_geometry(app, ordered):
    """Check actual row item coordinates and window/photo ownership."""
    result = []
    for entry in ordered:
        for item in app._entry_visuals[id(entry)]["canvas_items"]:
            kind = app.canvas.type(item)
            owner = app.canvas.itemcget(item, kind) if kind in ("window", "image") else None
            result.append((item, kind, tuple(app.canvas.coords(item)), owner))
    return tuple(result)


def _row_layer(app, ordered):
    """Confirm row identities and the exact native canvas/child ordering."""
    if (len(ordered) != len(app._entry_visuals)
            or len(ordered) != len(app.entry_editor_bindings)):
        return None
    items, widgets = [], []
    for entry, (editor, bound) in zip(ordered, app.entry_editor_bindings):
        record = app._entry_visuals.get(id(entry))
        if bound is not entry or record is None or editor not in record["widgets"]:
            return None
        items.extend(record["canvas_items"])
        widgets.extend(record["widgets"])
    zoom = vars(app).get("page_size_row")
    children = tuple(app.canvas.winfo_children())
    if zoom is not None:
        if zoom.winfo_ismapped() or children[:1] != (zoom,):
            return None
        children = children[1:]
    if tuple(widgets) != tuple(app.overlay_widgets) or tuple(widgets) != children:
        return None
    all_items = _items_without_cursor(app.canvas)
    if not items or tuple(items) != all_items[-len(items):]:
        return None
    return all_items, tuple(widgets)


def capture_plain_marker_layer(app, geometry, ordered):
    invalidate_plain_marker_layer(app)
    if ordered is None or len(ordered) < _MIN_ROWS:
        return
    try:
        if not _plain_view(app):
            return
        layer = _row_layer(app, ordered)
        if layer is not None:
            items, widgets = layer
            vars(app)[_RECEIPT] = _Layer(
                _context(app), geometry, weakref.ref(app.image), weakref.ref(app.photo),
                tuple(_row(app, e) for e in ordered), items, widgets,
                _row_geometry(app, ordered),
            )
    except (AttributeError, tk.TclError, OSError, RuntimeError, TypeError, ValueError, KeyError):
        # A display optimization is never an editing/persistence gate.
        return


def try_add_plain_marker(app, added, geometry):
    """Paint one row, keeping native child/Tab/stacking order, or redraw."""
    receipt = vars(app).pop(_RECEIPT, None)
    if receipt is None or vars(app).get("_project_switch_committing", False):
        return False
    prior_children = None
    try:
        if (not _plain_view(app) or geometry is not receipt.geometry
                or receipt.image_ref() is not app.image or receipt.photo_ref() is not app.photo
                or _context(app) != receipt.context):
            return False
        ordered = app._ordered_entries_reading_order()
        if sum(e is added for e in ordered) != 1:
            return False
        previous = [e for e in ordered if e is not added]
        if tuple(_row(app, e) for e in previous) != receipt.rows:
            return False
        layer = _row_layer(app, previous)
        if (layer != (receipt.items, receipt.widgets)
                or _row_geometry(app, previous) != receipt.row_geometry):
            return False
        # A full repaint normalizes existing editor drafts and loses old
        # focus. Retain only already-synchronized, unfocused native rows.
        if app.focus_get() in receipt.widgets:
            return False
        for editor, entry in app.entry_editor_bindings:
            if type(editor) is tk.Entry:
                text = editor.get()
                selected = editor.selection_present()
                at_initial_caret = editor.index("insert") == editor.index("end")
                unscrolled = editor.xview()[0] == 0.0
            elif type(editor) is VerticalWordText:
                text = editor.get("1.0", "end-1c")
                selected = bool(editor.tag_ranges("sel"))
                at_initial_caret = editor.index("insert") == editor.index("end-1c")
                unscrolled = editor.xview()[0] == 0.0 and editor.yview()[0] == 0.0
            else:
                return False
            if (text != entry.word or selected or not at_initial_caret or not unscrolled
                    or editor.cget("state") != "normal"):
                return False
        expected_rows = tuple(_row(app, entry) for entry in ordered)
        index = next(i for i, entry in enumerate(ordered) if entry is added)
        sibling = (app._entry_visuals[id(ordered[index + 1])]
                   if index + 1 < len(ordered) else None)
        size = (max(1, round(app.image.width * app.view_scale)),
                max(1, round(app.image.height * app.view_scale)))
        overlay_scale = app.view_scale / parameter_scale(app.image, app.settings)
        prior_children = set(app.canvas.winfo_children())
        with font_inventory_scope(), wordlist_render_scope(), candidate_render_scope():
            app._draw_entry_overlay(added, index, geometry, size, overlay_scale,
                                    processing_readonly=False)
        record = app._entry_visuals[id(added)]
        if sibling is not None:
            # Canvas window items have independent native window stacking.
            # Move both layers to the canonical reading-order position.
            for item in record["canvas_items"]:
                app.canvas.tag_lower(item, sibling["canvas_items"][0])
            for widget in record["widgets"]:
                widget.tk.call("lower", widget._w, sibling["widgets"][0]._w)
        app.overlay_widgets[:] = [
            widget for entry in ordered for widget in app._entry_visuals[id(entry)]["widgets"]
        ]
        editors = {id(entry): widget for widget, entry in app.entry_editor_bindings}
        app.entry_editor_bindings[:] = [(editors[id(entry)], entry) for entry in ordered]
        app._refresh_entry_index_labels()
        # Reapply the canonical theme, including any same-word style
        # refresh that occurred while an existing editor had focus.
        app._apply_current_appearance(app.canvas)
        if app.cursor_canvas_xy is not None:
            app.draw_cursor_guides(*app.cursor_canvas_xy)
        else:
            app.canvas.delete("cursor-guide")
        # The label refresher deliberately catches individual Tcl errors.
        # Verify its actual result before describing this paint as complete.
        for i, entry in enumerate(ordered):
            label = app._entry_visuals[id(entry)]["index_widget"]
            if label.cget("text") != app._entry_sequence_text(i, len(ordered)):
                return False
        capture_plain_marker_layer(app, geometry, ordered)
        fresh = vars(app).get(_RECEIPT)
        if (fresh is None or fresh.context != receipt.context or fresh.rows != expected_rows
                or tuple(id(e) for e in app.entries) != tuple(id(e) for e in ordered)):
            invalidate_plain_marker_layer(app)
            return False
        return True
    except (AttributeError, tk.TclError, OSError, RuntimeError, TypeError, ValueError, KeyError, IndexError):
        # A partial paint is disposable. The caller will rebuild using the
        # original model and its already-staged draft; remove only children
        # not registered with the normal overlay cleanup.
        if prior_children is not None:
            try:
                known = set(app.overlay_widgets)
                for widget in app.canvas.winfo_children():
                    if widget not in known and widget not in prior_children:
                        widget.destroy()
            except (AttributeError, tk.TclError, TypeError):
                pass
        return False
