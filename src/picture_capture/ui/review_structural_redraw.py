"""One-shot handoff from committed row membership to asynchronous Tk repaint."""
from __future__ import annotations

from tkinter import TclError

from ..proofreading.direct_review_save import has_current_simplified_edit


def _signature(view):
    app = view.parent
    rows = tuple(view.row_entries)
    live = tuple(app.entries)
    if (view._rendered_page_stem != app.current_page.stem
            or getattr(view, "_filter_rows_active", False)
            or app.current_page.stem in getattr(view, "_simplified_dirty_pages", ())
            or any(len(seq) != len(rows) for seq in (
                view.vars, view.simplified_vars, view.simplified_actual_values,
                view.simplified_manual_flags))):
        return None
    return (
        id(app.project), app.current_page, getattr(view, "_review_crop_render_generation", 0),
        tuple((id(e), e.x, e.y, id(v), id(s), s.get(), actual, manual)
              for e, v, s, actual, manual in zip(
                  rows, view.vars, view.simplified_vars, view.simplified_actual_values,
                  view.simplified_manual_flags)),
        tuple(sorted((id(e), e.x, e.y, e.word) for e in live)),
    )


def remember_committed_membership(view):
    """Called only after an owned delete or successful history publication."""
    vars(view).pop("_committed_redraw", None)
    try:
        signature = _signature(view)
        if signature is None:
            return
        rows = tuple(view.row_entries)
        live = tuple(view.parent.entries)
        before, after = {id(e) for e in rows}, {id(e) for e in live}
        if len(before) != len(rows) or len(after) != len(live) or len(before ^ after) != 1:
            return
        baseline = {}
        for i, row in enumerate(rows):
            original = view.vars[i].get()
            if id(row) in after:
                if original.strip() != row.word or has_current_simplified_edit(
                    view, row, original.strip(), view.simplified_vars[i].get().strip(),
                    view.simplified_actual_values[i], view.simplified_manual_flags[i],
                ):
                    return
            baseline[id(row)] = original if id(row) not in after else row.word
        # Keep references until consumption so replacement objects cannot reuse ids.
        view._committed_redraw = (signature, baseline, rows, live, tuple(view.vars),
                                  tuple(view.simplified_vars), view.parent.project)
    except (AttributeError, IndexError, RuntimeError, TclError, TypeError, ValueError):
        return


def committed_baseline(view):
    receipt = vars(view).get("_committed_redraw")
    if receipt is not None:
        try:
            if _signature(view) == receipt[0]:
                return receipt[1]
        except (AttributeError, IndexError, RuntimeError, TclError, TypeError, ValueError):
            pass
    return None


def _pending_append_owner(view):
    app = view.parent
    return (app.project, app.current_page, getattr(view, "_review_crop_render_generation", 0))


def pending_append_rows(view):
    """Prove an uncommitted canvas addition has not replaced any bound row."""
    receipt = vars(view).get("_pending_canvas_append")
    if receipt is None:
        return None
    project, page, generation, old_rows, old_geometry, originals, simplified, _, additions = receipt
    live_project, live_page, live_generation = _pending_append_owner(view)
    if live_project is not project or live_page != page or live_generation != generation:
        return None
    rows = tuple(view.row_entries)
    expected = {id(e) for e in (*old_rows, *additions)}
    live = tuple(view.parent.entries)
    if (getattr(view, "_r3_simplified_capture_blocked", False)
            or tuple(map(id, rows)) != tuple(map(id, old_rows))
            or tuple(map(id, view.vars)) != tuple(map(id, originals))
            or tuple(map(id, view.simplified_vars)) != tuple(map(id, simplified))
            or len({(e.x, e.y) for e in live}) != len(live)
            or tuple((e.x, e.y) for e in rows) != old_geometry
            or len(live) != len(expected) or {id(e) for e in live} != expected):
        return None
    from .review_simplified_workflow import _owned_rendered_simplified_rows
    if rows:
        return _owned_rendered_simplified_rows(view, live_entries=old_rows)
    return () if not view.vars and not view.simplified_vars else None


def prepare_canvas_append(app):
    """Take a receipt before membership changes; never capture or commit text."""
    view = getattr(app, "review_window", None)
    if (view is None or not view.winfo_exists() or getattr(view, "_filter_rows_active", False)
            or getattr(view, "_rendered_page_stem", "") != app.current_page.stem):
        return None
    if "_pending_canvas_append" in vars(view):
        if pending_append_rows(view) is None:
            raise RuntimeError("Canvas add has no current review row owner")
        return view, view._pending_canvas_append
    if "_committed_redraw" in vars(view) or getattr(view, "_r3_simplified_capture_blocked", False):
        raise RuntimeError("Review repaint not yet complete")
    from .review_simplified_workflow import _owned_rendered_simplified_rows
    if not app.entries and not view.row_entries and not view.vars and not view.simplified_vars:
        rows = ()
    else:
        rows = _owned_rendered_simplified_rows(view)
        if rows is None:
            raise RuntimeError("Canvas add has no current review row owner")
    geometry = tuple((e.x, e.y) for e in rows)
    evidence = ("_pending_evidence_add" in vars(app), vars(app).get("_pending_evidence_add"))
    return view, (*_pending_append_owner(view), rows, geometry, tuple(view.vars),
                  tuple(view.simplified_vars), evidence, ())


def finish_canvas_append(prepared, entry):
    """Request a same-page repaint without writing provisional words to disk."""
    if prepared is not None:
        view, receipt = prepared
        view._pending_canvas_append = (*receipt[:-1], (*receipt[-1], entry))
        view._request_render_rows(focus_index=view.active_index)


def cancel_unrendered_canvas_append(view):
    """On crop failure, roll back only exact, unedited, never-shown markers."""
    if pending_append_rows(view) is None:
        return False
    app = view.parent
    saved_evidence, additions = view._pending_canvas_append[-2:]
    if any(str(entry.word) for entry in additions):
        return False
    added_ids = {id(entry) for entry in additions}
    if any(id(entry) in added_ids for _, entry in getattr(app, "entry_editor_bindings", ())):
        return False
    app.entries[:] = [entry for entry in app.entries if id(entry) not in added_ids]
    if saved_evidence[0]:
        app._pending_evidence_add = saved_evidence[1]
    else:
        vars(app).pop("_pending_evidence_add", None)
    vars(view).pop("_pending_canvas_append", None)
    return True


def refresh_review_order_after_sections(app):
    """Refresh only an ordinary same-page Review whose exact rows were reordered."""
    view = getattr(app, "review_window", None)
    page = getattr(app, "current_page", None)
    if (view is None or page is None or getattr(view, "parent", None) is not app
            or getattr(view, "_filter_rows_active", False)
            or getattr(view, "_rendered_page_stem", "") != page.stem):
        return
    if "_pending_canvas_append" in vars(view) or "_committed_redraw" in vars(view):
        return
    try:
        if not view.winfo_exists():
            return
        old = tuple(map(id, view.row_entries))
        current = tuple(map(id, app._ordered_entries_reading_order()))
        if (old != current and len(old) == len(current) == len(set(old)) == len(set(current))
                and set(old) == set(current)):
            active = view.active_index
            focus = current.index(old[active]) if 0 <= active < len(old) else 0
            view._request_render_rows(focus_index=focus)
    except TclError:
        # The sidecar has already committed; a closed view needs no repaint.
        return
