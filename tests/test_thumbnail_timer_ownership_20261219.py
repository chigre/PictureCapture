"""Late thumbnail timer callbacks cannot supersede a live refresh or poll."""
from types import SimpleNamespace as NS
import tkinter as tk

import pytest

from picture_capture.ui.page_thumbnails import PageThumbnailController


class Scheduler:
    def __init__(self, *, reuse=False):
        self.calls = []
        self.cancelled = []
        self.refuse = False
        self.cancel_refused = False
        self.reuse = reuse

    def after(self, delay, callback):
        if self.refuse:
            raise tk.TclError("registration refused")
        self.calls.append((delay, callback))
        return "shared" if self.reuse else str(len(self.calls))

    def after_idle(self, callback):
        return self.after(None, callback)

    def after_cancel(self, job):
        self.cancelled.append(job)
        if self.cancel_refused:
            raise tk.TclError("cancel refused")


def controller(*, reuse=False):
    view = PageThumbnailController.__new__(PageThumbnailController)
    view.app = Scheduler(reuse=reuse)
    view._tasks = NS(active=1)
    view._worker_pending = {7: (1, ())}
    view._visible_order = []
    view._poll_job = None
    view._refresh_job = None
    view._poll_background = False
    view._visible_enabled = lambda: True
    view.delivered = []
    view._collect_results = lambda: view.delivered.append("poll")
    view._render_visible = lambda: view.delivered.append("refresh")
    return view


@pytest.mark.parametrize("reuse", [False, True])
def test_visible_poll_preemption_rejects_late_background_timer(reuse):
    view = controller(reuse=reuse)
    view._schedule_poll()
    view.app.cancel_refused = True
    view._visible_order = ["7"]
    view._schedule_poll()
    assert [delay for delay, _ in view.app.calls] == [50, 4]
    assert view.app.cancelled == ([] if reuse else ["1"])
    job = view._poll_job
    view.app.calls[0][1]()
    assert view._poll_job == job and not view.delivered
    view.app.calls[1][1]()
    assert view._poll_job is None and view.delivered == ["poll"]
    view.app.calls[1][1]()
    assert view.delivered == ["poll"]


def test_failed_visible_poll_replacement_keeps_background_observer():
    view = controller()
    view._schedule_poll()
    view.app.refuse = True
    view._visible_order = ["7"]
    view._schedule_poll()
    assert view._poll_job == "1" and view._poll_background
    assert not view.app.cancelled
    view.app.calls[0][1]()
    assert view.delivered == ["poll"] and view._poll_job is None


@pytest.mark.parametrize("reuse", [False, True])
def test_retired_refresh_cannot_clear_new_refresh_after_project_change(reuse):
    view = controller(reuse=reuse)
    view.request_visible()
    view.app.cancel_refused = True
    view._retire_timer("_refresh_job")
    view.request_visible()
    job = view._refresh_job
    view.app.calls[0][1]()
    assert view._refresh_job == job and not view.delivered
    view.app.calls[1][1]()
    assert view.delivered == ["refresh"] and view._refresh_job is None


def test_failed_initial_refresh_registration_is_retryable():
    view = controller()
    view.app.refuse = True
    view.request_visible()
    assert view._refresh_job is None
    view.app.refuse = False
    view.request_visible()
    view.request_visible()
    assert len(view.app.calls) == 1
    view.app.calls[0][1]()
    assert view.delivered == ["refresh"]
