"""Idle geometry work cannot center a numeric row in a replacement view."""
from types import SimpleNamespace as NS
import tkinter as tk

import pytest

from picture_capture.ui import page_index_workflow as owner


@pytest.mark.parametrize("change", ["none", "project", "tree", "generation", "page", "reorder"])
def test_centering_checks_view_after_idle_and_uses_live_order(change):
    moves, refresh, queried = [], [], []
    rows = ["0", "1", "2", "3", "4"]
    tree = NS(yview=lambda: (0., .4), yview_moveto=moves.append)
    def children(_):
        queried.append(True)
        return tuple(rows)
    tree.get_children = children
    app = NS(page_list=tree, project=object(), _page_meta_generation=1, current_index=3,
             _schedule_page_cell_overlay_refresh=lambda: refresh.append(True))
    def idle():
        if change == "project":
            app.project = object()
        elif change == "tree":
            app.page_list = NS()
        elif change == "generation":
            app._page_meta_generation += 1
        elif change == "page":
            app.current_index = 4
        elif change == "reorder":
            rows[:] = ["3", "2", "1", "4", "0"]
    tree.update_idletasks = idle
    owner._center_page_list_iid(app, NS(tk=tk), "3")
    if change in ("none", "reorder"):
        assert moves == pytest.approx([.5 if change=="none" else 0.])
        assert queried == refresh == [True]
    else:
        assert not moves and not queried and not refresh


def test_replaced_project_during_scroll_does_not_refresh_new_overlays():
    calls = []
    tree = NS(update_idletasks=lambda:None, get_children=lambda _: ("0","1","2"),
              yview=lambda: (0., .3))
    app = NS(page_list=tree, project=object(), current_index=1,
             _schedule_page_cell_overlay_refresh=lambda:calls.append(True))
    def move(_):
        app.project=object()
    tree.yview_moveto=move
    owner._center_page_list_iid(app, NS(tk=tk), "1")
    assert not calls
