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
