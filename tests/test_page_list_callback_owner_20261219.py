"""Old page-list sort and overlay timers cannot take newer viewport jobs."""
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui import page_index_workflow as owner


def harness(kind):
    timers, actions = [], []
    def after(delay, callback):
        timers.append((delay, callback))
        return "reused"
    view = NS(page_list=object(), project=object(), _page_list_sort_column="page",
              _page_list_sort_job=None, _page_overlay_refresh_job=None,
              after=after, after_idle=lambda callback:after(None,callback),
              _apply_page_list_sort=lambda **kw:actions.append(("sort",kw)),
              _refresh_lined_cell_overlays=lambda:actions.append("labels"),
              _page_index_grid=NS(repaint=lambda **kw:actions.append("grid")),
              _page_thumbnails=NS(request_visible=lambda:actions.append("thumbnails")))
    if kind=="sort":
        schedule=lambda:owner._schedule_page_list_resort(view,None)
        attr="_page_list_sort_job"
        expected=[("sort",{"ensure_current_visible":False})]
    else:
        schedule=lambda:owner._schedule_page_cell_overlay_refresh(view,None)
        attr="_page_overlay_refresh_job"
        expected=["labels","grid","thumbnails"]
    return view,timers,actions,schedule,attr,expected


@pytest.mark.parametrize("kind",["sort","overlay"])
@pytest.mark.parametrize("replace",["project","tree","cancel"])
def test_pending_timer_coalesces_only_same_owner(kind,replace):
    v,timers,actions,schedule,attr,expected=harness(kind)
    schedule()
    schedule()
    assert len(timers)==1
    if replace=="project":
        v.project=object()
    elif replace=="tree":
        v.page_list=object()
    else:
        setattr(v,attr,None)
    schedule()
    assert len(timers)==2
    timers[0][1]()
    assert not actions and getattr(v,attr)=="reused"
    timers[1][1]()
    timers[1][1]()
    assert actions==expected and getattr(v,attr) is None
    assert [d for d,_ in timers]==([80,80] if kind=="sort" else [None,None])


@pytest.mark.parametrize("kind",["sort","overlay"])
def test_retired_callback_without_replacement_does_not_paint(kind):
    v,timers,actions,schedule,attr,_=harness(kind)
    schedule()
    v.project=object()
    timers[0][1]()
    assert not actions and getattr(v,attr) is None


@pytest.mark.parametrize("stage",["labels","grid"])
def test_overlay_stops_after_reentrant_project_change(stage):
    v,timers,actions,schedule,_,_=harness("overlay")
    def change():
        actions.append(stage)
        v.project=object()
    if stage=="labels":
        v._refresh_lined_cell_overlays=change
    else:
        v._page_index_grid.repaint=lambda **kw:change()
    schedule()
    timers[0][1]()
    assert actions==(["labels"] if stage=="labels" else ["labels","grid"])
