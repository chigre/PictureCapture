"""Bound background thumbnail filesystem probes per UI dispatch."""
from pathlib import Path
from types import SimpleNamespace as NS

from picture_capture.ui import page_thumbnails as ui


class Tasks:
    def __init__(self, refuse=False):
        self.active = 0
        self.calls = []
        self.refuse = refuse

    def submit(self, index, token, root, path, names):
        self.calls.append(index)
        if self.refuse:
            return None
        self.active += 1
        return len(self.calls)


def controller(count, valid=(), refuse=False):
    view = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    view.app = NS(project=NS(root=Path("."), images=[Path(str(i)) for i in range(count)]),
                  current_index=0)
    view.tree = NS(get_children=lambda _: tuple(str(i) for i in range(count)))
    view._visible_enabled = lambda: True
    view._foreground_page_work_pending = lambda: False
    view._cache_names_for_project = lambda: {}
    view._warm_project_key = view._current_project_id()
    view._warm_priority_key = None
    view._warm_done = set()
    view._warm_order = []
    view._warm_cursor = 0
    view._visible_order = []
    view._worker_pending = {}
    view._worker_failures = {}
    view._attached = {}
    view._photos = {}
    view._generation = 0
    view._refresh_job = None
    view._poll_job = None
    view._tasks = Tasks(refuse)
    view.probes = []
    view.timers = []
    valid = set(valid)
    def key(index):
        view.probes.append(index)
        return (index,) if index in valid else None
    view._view_key = key
    def after(delay, callback):
        view.timers.append((delay, callback))
        return str(len(view.timers))
    view.app.after = after
    # The real refresh also rechecks visible rows. Isolate background
    # continuation without any additional viewport file probes.
    def refresh():
        view._refresh_job = None
        view._dispatch_jobs()
    view._render_visible = refresh
    return view


def test_missing_pages_are_probed_in_bounded_slices_until_valid_pages():
    view = controller(1000, valid=(100, 101))
    view._dispatch_jobs()
    assert len(view.probes) == ui._WARM_PROBE_BUDGET + 1
    assert not view._tasks.calls and view.timers[0][0] == 12
    for _ in range(10):
        if view._tasks.active == 2:
            break
        before = len(view.probes)
        view.timers[-1][1]()
        assert len(view.probes) - before <= ui._WARM_PROBE_BUDGET + 1
    assert view._tasks.calls == [100, 101]
    assert view.probes == list(range(102))
    assert view._warm_done == set(range(100))


def test_all_missing_pages_finish_without_idle_retry():
    view = controller(100)
    view._dispatch_jobs()
    for _ in range(10):
        if view._refresh_job is None:
            break
        view.timers[-1][1]()
    assert view.probes == list(range(100))
    assert view._warm_done == set(range(100))
    assert view._refresh_job is None
    assert not view._tasks.calls


def test_pending_visible_ticket_needs_no_redundant_source_probe():
    view = controller(4, valid=range(4))
    view._visible_order = ["0", "1"]
    view._worker_pending = {0: (1, (0, (0,)))}
    view._tasks.active = 1
    view._dispatch_jobs()
    assert view.probes == [1]
    assert view._tasks.calls == [1]


def test_refused_submission_does_not_scan_remaining_project():
    view = controller(1000, valid=range(1000), refuse=True)
    view._dispatch_jobs()
    assert view.probes == [0]
    assert view._tasks.calls == [0]
    assert not view.timers
