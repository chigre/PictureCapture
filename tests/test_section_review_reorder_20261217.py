from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.models import Entry
from picture_capture.ui.review_structural_redraw import refresh_review_order_after_sections


def _page():
    old = [Entry("one", 80, 90), Entry("two", 80, 360), Entry("three", 400, 90)]
    pending = []
    app = SimpleNamespace(current_page=Path("project/p.png"))
    ordered = [old[0], old[2], old[1]]
    app._ordered_entries_reading_order = lambda: ordered
    view = SimpleNamespace(
        parent=app, _rendered_page_stem="p", row_entries=old, active_index=1,
        winfo_exists=lambda: True, _request_render_rows=lambda **kw: pending.append(kw),
    )
    app.review_window = view
    return app, view, ordered, pending


def test_section_reorder_refreshes_review_and_keeps_focus_on_its_entry():
    app, _, _, requested = _page()
    refresh_review_order_after_sections(app)
    assert requested == [{"focus_index": 2}]


@pytest.mark.parametrize("state", ["unchanged", "replacement", "different_page", "filter", "pending_append", "pending_commit"])
def test_section_reorder_does_not_touch_unrelated_view(state):
    app, view, order, requested = _page()
    if state == "unchanged":
        order[:] = view.row_entries
    elif state == "replacement":
        order[0] = replace(order[0])
    elif state == "different_page":
        view._rendered_page_stem = "other"
    elif state == "filter":
        view._filter_rows_active = True
    elif state == "pending_append":
        view._pending_canvas_append = object()
    else:
        view._committed_redraw = object()
    refresh_review_order_after_sections(app)
    assert requested == []
