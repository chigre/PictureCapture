"""Navigation centering and coalesced sort must not cross view ownership."""
from types import SimpleNamespace as NS
import tkinter as tk
import pytest

from picture_capture.ui.page_index_workflow import (
    _center_page_list_iid, _schedule_page_list_resort,
)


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
    _center_page_list_iid(app, NS(tk=tk), "3")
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
    _center_page_list_iid(app, NS(tk=tk), "1")
    assert not calls


def sort_harness():
    timers, calls = [], []
    def after(delay, run):
        assert delay == 80
        timers.append(run)
        return "reused"
    app = NS(project=object(), page_list=object(), _page_list_sort_column="page",
             _page_list_sort_job=None, after=after,
             _apply_page_list_sort=lambda **kw: calls.append(kw))
    return app,timers,calls


def test_old_sort_timer_does_not_consume_reused_handle():
    app,timers,calls=sort_harness()
    _schedule_page_list_resort(app,None)
    _schedule_page_list_resort(app,None)
    assert len(timers)==1
    app._page_list_sort_job=None
    _schedule_page_list_resort(app,None)
    timers[0]()
    assert app._page_list_sort_job=="reused" and not calls
    timers[1]()
    timers[1]()
    assert calls==[{"ensure_current_visible":False}]
    assert app._page_list_sort_job is None


@pytest.mark.parametrize("change", ["project", "tree", "column", "cancel"])
def test_retired_sort_timer_does_not_reorder_other_view(change):
    app,timers,calls=sort_harness()
    _schedule_page_list_resort(app,None)
    if change=="project":
        app.project=object()
    elif change=="tree":
        app.page_list=object()
    elif change=="column":
        app._page_list_sort_column=None
    else:
        app._page_list_sort_job=None
    timers[0]()
    assert not calls and app._page_list_sort_job is None
