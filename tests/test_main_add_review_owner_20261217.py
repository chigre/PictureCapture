from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.models import Entry
from picture_capture.ui.review_structural_redraw import (
    cancel_unrendered_canvas_append,
    finish_canvas_append,
    pending_append_rows,
    prepare_canvas_append,
)


def _owners():
    row = Entry("one", 80, 76)
    app = SimpleNamespace(entries=[row], project=object(), current_page=Path("project/p.png"))
    requests = []
    view = SimpleNamespace(
        parent=app, row_entries=[row], vars=[object()], simplified_vars=[object()],
        simplified_actual_values=[None], simplified_manual_flags=[False],
        _rendered_page_stem="p", _review_crop_render_generation=2, active_index=0,
        winfo_exists=lambda: True, _request_render_rows=lambda **kw: requests.append(kw),
    )
    app.review_window = view
    return app, view, row, requests


def _add(app, row):
    owner = prepare_canvas_append(app)
    app.entries.append(row)
    finish_canvas_append(owner, row)


def test_rapid_canvas_additions_keep_the_prior_rendered_owner():
    app, view, old, requests = _owners()
    _add(app, Entry("", 80, 62))
    _add(app, Entry("", 80, 140))
    app.entries.sort(key=lambda row: row.y)
    assert pending_append_rows(view) == (old,)
    assert requests == [{"focus_index": 0}, {"focus_index": 0}]


@pytest.mark.parametrize("change", ["project", "generation", "existing", "extra", "coordinates", "row_moved", "variable", "duplicate", "blocked"])
def test_canvas_append_rejects_an_unowned_change(change):
    app, view, old, _ = _owners()
    _add(app, Entry("", 80, 140))
    if change == "project":
        app.project = object()
    elif change == "generation":
        view._review_crop_render_generation += 1
    elif change == "existing":
        app.entries[0] = replace(old)
    elif change == "extra":
        app.entries.append(Entry("", 80, 180))
    elif change == "coordinates":
        old.y += 1
    elif change == "row_moved":
        view.row_entries[0] = replace(old)
    elif change == "variable":
        view.simplified_vars[0] = object()
    elif change == "duplicate":
        app.entries[1].y = old.y
    else:
        view._r3_simplified_capture_blocked = True
    assert pending_append_rows(view) is None
    with pytest.raises(RuntimeError):
        prepare_canvas_append(app)


def test_partial_binding_cannot_authorize_canvas_add():
    app, view, _, _ = _owners()
    view.simplified_manual_flags.clear()
    with pytest.raises(RuntimeError):
        prepare_canvas_append(app)
    assert "_pending_canvas_append" not in vars(view)


def test_focused_or_closed_review_is_not_the_append_owner():
    app, view, _, _ = _owners()
    view._filter_rows_active = True
    assert prepare_canvas_append(app) is None
    view._filter_rows_active = False
    view.winfo_exists = lambda: False
    assert prepare_canvas_append(app) is None

def test_crop_failure_rolls_back_only_blank_unrendered_markers_and_evidence():
    app, view, old, _ = _owners()
    snapshot = object()
    app._pending_evidence_add = snapshot
    new = Entry("", 80, 140)
    _add(app, new)
    app._pending_evidence_add = False
    new.word = "changed concurrently"
    assert not cancel_unrendered_canvas_append(view)
    assert len(app.entries) == 2
    new.word = ""
    app.entry_editor_bindings = [(object(), new)]
    assert not cancel_unrendered_canvas_append(view)
    app.entry_editor_bindings.clear()
    assert cancel_unrendered_canvas_append(view)
    assert len(app.entries) == 1 and app.entries[0] is old
    assert len(view.vars) == 1 and len(view.simplified_vars) == 1
    assert app._pending_evidence_add is snapshot
    assert "_pending_canvas_append" not in vars(view)
