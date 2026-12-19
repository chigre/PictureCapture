"""Focused save timer identities are independent of scheduler handle reuse."""
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui.focused_save_timer import schedule_focused_save_flush


@pytest.mark.parametrize("handle", [0, "same"])
def test_repeated_handle_cannot_transfer_timer_ownership(handle):
    callbacks, calls = [], []
    view = NS(_filter_save_job=None, _flush_focused_changes=lambda: calls.append(True),
              after=lambda delay, cb: callbacks.append(cb) or handle)
    schedule_focused_save_flush(view, 160)
    schedule_focused_save_flush(view, 1)
    callbacks[0]()
    assert not calls and view._filter_save_job == handle
    callbacks[1]()
    callbacks[1]()
    assert calls == [True] and view._filter_save_job is None


def test_manual_flush_or_close_retires_callback():
    callbacks = []
    view = NS(_filter_save_job=None, after=lambda _, cb: callbacks.append(cb) or "id",
              _flush_focused_changes=lambda: pytest.fail("retired callback dispatched"))
    schedule_focused_save_flush(view, 160)
    view._filter_save_job = None
    callbacks[0]()


def test_scheduler_failure_does_not_reactivate_old_timer():
    callbacks = []
    view = NS(after=lambda _, cb: callbacks.append(cb) or "old",
              _flush_focused_changes=lambda: pytest.fail("retired callback dispatched"))
    schedule_focused_save_flush(view, 160)
    def fail(*args):
        raise RuntimeError("scheduler failed")
    view.after = fail
    with pytest.raises(RuntimeError, match="scheduler failed"):
        schedule_focused_save_flush(view, 1)
    callbacks[0]()
    assert view._filter_save_job is None
