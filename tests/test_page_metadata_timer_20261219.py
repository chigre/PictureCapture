"""Every page inventory callback belongs to one timer, even reused Tcl IDs."""
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui.page_metadata_timer import schedule_page_metadata_step


def harness():
    view=NS(project=object(),_page_meta_generation=1,_page_meta_job=None)
    calls,timers=[],[]
    def after(delay,callback):
        timers.append((delay,callback))
        return "reused"
    view.after=after
    view.after_idle=lambda callback:after(None,callback)
    view._refresh_page_metadata_step=lambda g,s:calls.append((g,s))
    return view,calls,timers


@pytest.mark.parametrize("delay",[None,12,48])
def test_reused_timer_does_not_transfer_dispatch(delay):
    view,calls,timers=harness()
    schedule_page_metadata_step(view,1,0,delay=delay)
    schedule_page_metadata_step(view,1,8,delay=delay)
    timers[0][1]()
    assert not calls and view._page_meta_job=="reused"
    timers[1][1]()
    timers[1][1]()
    assert calls==[(1,8)] and view._page_meta_job is None
    assert view._page_meta_timer_owner is None
    assert [d for d,_ in timers]==[delay,delay]


@pytest.mark.parametrize("change",["project","generation","state","cancel"])
def test_retired_source_does_not_start_inventory(change):
    view,calls,timers=harness()
    state=(1,{})
    view._page_meta_directory_index=state
    schedule_page_metadata_step(view,1,8,delay=12,state=state)
    if change=="project":
        view.project=object()
    elif change=="generation":
        view._page_meta_generation=2
    elif change=="state":
        view._page_meta_directory_index=(1,{})
    else:
        view._page_meta_job=None
    timers[0][1]()
    assert not calls
    if change=="state":
        assert view._page_meta_directory_index is not state


def test_new_timer_survives_old_callback_and_failed_registration():
    view,calls,timers=harness()
    schedule_page_metadata_step(view,1,0)
    token=view._page_meta_timer_owner
    def fail(*_):
        raise RuntimeError("registration refused")
    view.after=fail
    with pytest.raises(RuntimeError):
        schedule_page_metadata_step(view,1,8,delay=12)
    assert view._page_meta_timer_owner is token and view._page_meta_job=="reused"
    timers[0][1]()
    assert calls==[(1,0)]
