"""Focused review exits must not consume an unresolved save as a clean queue."""
from types import SimpleNamespace

import pytest

from picture_capture.ui import focused_filter_workflow, review_close_actions, review_workspace_workflow


class Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


@pytest.mark.parametrize("action", ["close", "batch", "mode"])
@pytest.mark.parametrize("fault", ["none", "prior_uncertain", "prior_launch", "new_uncertain", "new_launch"])
def test_focused_exit_keeps_unresolved_owner(action, fault):
    calls, notes = [], []
    review = SimpleNamespace(
        _filter_rows_active=True, _filter_save_running=False,
        _filter_pending_changes={}, _filter_save_uncertain_pages=set(),
        _filter_save_launch_failed=False, _filter_close_after_save=True,
        filtered_targets=[object(), object()], filtered_batch_index=0,
        _filter_available_target_count=lambda: 2, _focused_batch_size=lambda: 1,
        review_mode_var=Var("single"), _filter_batch_render_cache={"keep": object()},
        _filter_prefetch_key=("keep",),
        _finish_close_review=lambda: calls.append("close"),
        _request_filter_batch_render=lambda: calls.append("batch"),
        _request_render_rows=lambda **kw: calls.append("mode"),
        _set_filter_navigation=lambda active: calls.append("navigation"),
        parent=SimpleNamespace(status_var=SimpleNamespace(set=notes.append),
                               _invalidate_ui_worker=lambda key: calls.append("invalidate")),
    )
    if fault == "prior_uncertain":
        review._filter_save_uncertain_pages = {0}
    elif fault == "prior_launch":
        review._filter_save_launch_failed = True

    def flush():
        calls.append("flush")
        if fault == "new_uncertain":
            review._filter_save_uncertain_pages = {0}
        elif fault == "new_launch":
            review._filter_save_launch_failed = True

    review._flush_focused_changes_now = flush
    if action == "close":
        review_close_actions.close_review(review, showerror=lambda *a, **kw: pytest.fail("unexpected modal"))
    elif action == "batch":
        focused_filter_workflow.change_filter_batch(review, None, 1)
    else:
        review_workspace_workflow._change_review_mode(review, None)

    if fault == "none":
        assert action in calls and calls.count("flush") == 1
        return
    assert action not in calls
    assert review._filter_rows_active and review.filtered_batch_index == 0
    assert review._filter_batch_render_cache and review._filter_prefetch_key == ("keep",)
    assert "invalidate" not in calls and "navigation" not in calls
    assert calls.count("flush") == (0 if fault.startswith("prior") else 1)
    assert notes
    if action == "close":
        assert not review._filter_close_after_save
    if action == "mode":
        assert review.review_mode_var.get() == "filter"


@pytest.mark.parametrize("failure", [OSError, RuntimeError, ValueError])
def test_focused_mode_switch_restores_selector_on_synchronous_flush_failure(failure):
    row = object()
    pending = {0: {"draft": row}}
    status = []

    def fail():
        raise failure("synthetic write/poll failure")

    review = SimpleNamespace(
        review_mode_var=Var("single"), _filter_rows_active=True,
        _filter_pending_changes=pending, _filter_current_batch_targets=[row],
        _flush_focused_changes_now=fail,
        _request_render_rows=lambda **_: pytest.fail("must not replace draft widgets"),
        parent=SimpleNamespace(status_var=SimpleNamespace(set=status.append)),
    )
    review_workspace_workflow._change_review_mode(review, None)
    assert review.review_mode_var.get() == "filter"
    assert review._filter_rows_active and review._filter_pending_changes is pending
    assert review._filter_current_batch_targets[0] is row
    assert status and "已保留当前编辑" in status[-1]
