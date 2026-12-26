"""A retired row-height debounce cannot consume the newer timer or editor."""
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui.review_crop_actions import _schedule_review_crop_height_update


class Text:
    def __init__(self, value):
        self.value = value
    def get(self):
        return self.value


def setup():
    timers, calls, cancelled = [], [], []
    def after(delay, callback):
        assert delay == 120
        timers.append(callback)
        return str(len(timers))
    v = NS(vars=[Text("字")], _review_crop_single_flags=[False],
           _review_crop_height_jobs={}, _review_crop_render_generation=1,
           after=after, after_cancel=cancelled.append,
           _refresh_review_row_crop=calls.append)
    deps = NS(tk=NS(TclError=RuntimeError),
              _focused_review_is_single_character=lambda text: len(text)==1)
    _schedule_review_crop_height_update(v, deps, 0)
    return v, deps, timers, calls, cancelled


def test_retired_timer_cannot_remove_or_launch_replacement():
    v, deps, timers, calls, cancelled = setup()
    _schedule_review_crop_height_update(v, deps, 0)
    assert cancelled==["1"]
    timers[0]()
    assert v._review_crop_height_jobs=={0:"2"} and not calls
    timers[1]()
    assert calls==[0] and not v._review_crop_height_jobs
    timers[1]()
    assert calls==[0]


@pytest.mark.parametrize("change", ["variable", "list", "generation", "filter",
                                    "flags", "text", "jobs", "cancel"])
def test_retired_editor_or_no_longer_needed_crop_does_not_launch(change):
    v, deps, timers, calls, cancelled = setup()
    if change=="variable":
        v.vars[0]=Text("字")
    elif change=="list":
        v.vars=list(v.vars)
    elif change=="generation":
        v._review_crop_render_generation+=1
    elif change=="filter":
        v._filter_rows_active=True
    elif change=="flags":
        v._review_crop_single_flags[0]=True
    elif change=="text":
        v.vars[0].value="雙字"
    elif change=="jobs":
        v._review_crop_height_jobs={0:"new"}
    else:
        v.vars[0].value="雙字"
        _schedule_review_crop_height_update(v,deps,0)
    timers[0]()
    assert not calls
    assert v._review_crop_height_jobs==({0:"new"} if change=="jobs" else {})
