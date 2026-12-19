"""Thumbnail scheduling: current/below-first, reprioritization, bounded async jobs."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace
from PIL import Image

from picture_capture.thumbnail.tasks import ThumbnailResult
from picture_capture.ui import page_thumbnails as ui


class _FakeTree:
    def __init__(self, rows):
        self.rows = tuple(str(v) for v in rows)

    def get_children(self, _parent=""):
        return self.rows

    def exists(self, iid):
        return str(iid) in self.rows


class _FakeApp:
    def __init__(self, root, count):
        self.current_index = 3
        self._page_list_sort_column = "illustrations"
        self._page_list_sort_descending = True
        paths = [root / f"page-{index:04}.png" for index in range(count)]
        for path in paths:
            path.write_bytes(b"synthetic-stat-test")
        self.project = SimpleNamespace(root=root, images=paths)
        self.workspace_mode = "正常"
        self.jobs = []

    def after(self, interval_ms, callback):
        self.jobs.append((interval_ms, callback))
        return str(len(self.jobs))

    def after_cancel(self, _job):
        return None


class _Tasks:
    def __init__(self, *, failed=()):
        self.calls = []
        self.pending = []
        self.failed = set(failed)
        self.serial = 0

    @property
    def active(self):
        return len(self.pending)

    def submit(self, index, token, root, source, names):
        assert names[str(source.resolve())] == source.stem + ".png"
        assert self.active < 2
        self.calls.append(index)
        self.serial += 1
        self.pending.append(ThumbnailResult(
            self.serial, index, token,
            Image.new("RGB", (320, 448), (index, 0, 0)),
            "bad scan" if index in self.failed else None,
        ))
        return self.serial

    def collect(self):
        items = list(self.pending)
        self.pending.clear()
        return items

    def cancel_pending(self):
        self.pending.clear()


class _Checked:
    def get(self):
        return True


def _controller(app, rows, failed=()):
    preview = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    preview.app = app
    preview.tree = _FakeTree(rows)
    preview.enabled_var = _Checked()
    preview.width = ui.DEFAULT_THUMBNAIL_WIDTH
    preview._tasks = _Tasks(failed=failed)
    preview._photos = OrderedDict()
    preview._attached = {}
    preview._generation = 0
    preview._worker_pending = {}
    preview._worker_failures = {}
    preview._refresh_job = None
    preview._poll_job = None
    preview._visible_order = []
    preview._empty_view_retries = 0
    preview._warm_project_key = None
    preview._warm_priority_key = None
    preview._warm_done = set()
    preview._warm_order = []
    preview._cache_project_key = None
    preview._cache_names = {}
    return preview


def _finish_all(preview, expected):
    for _ in range(expected):
        if not preview._tasks.pending:
            break
        preview._collect_results()


def test_prioritize_current_then_rows_below_in_sorted_index():
    assert ui.prioritized_page_indices(
        6, 3, ("2", "4", "1", "3", "5", "0"),
    ) == [3, 5, 0, 2, 4, 1]


def test_unsorted_index_resumes_above_after_current():
    assert ui.prioritized_page_indices(6, 4, tuple(str(n) for n in range(6))) == [
        4, 5, 0, 1, 2, 3,
    ]


def test_filtered_rows_still_eventually_cover_all_pages():
    order = ui.prioritized_page_indices(6, 4, ("1", "4", "2", "garbled", "4"))
    assert order[:2] == [4, 2]
    assert sorted(order) == list(range(6))


def test_first_enable_queues_current_downward_then_other_rows(tmp_path):
    app = _FakeApp(tmp_path, 6)
    preview = _controller(app, ("2", "4", "1", "3", "5", "0"))
    preview._schedule_warm_cache()
    assert preview._tasks.calls == [3, 5]  # Only two jobs outstanding.
    _finish_all(preview, 10)
    assert preview._tasks.calls == [3, 5, 0, 2, 4, 1]
    assert preview._warm_done == set(range(6))
    assert not preview._tasks.pending


def test_navigation_reprioritizes_unsubmitted_work_and_keeps_completed(tmp_path):
    app = _FakeApp(tmp_path, 6)
    app.current_index = 1
    app._page_list_sort_column = None
    app._page_list_sort_descending = False
    preview = _controller(app, range(6))
    preview._schedule_warm_cache()
    assert preview._tasks.calls == [1, 2]
    app.current_index = 4
    _finish_all(preview, 10)
    assert preview._tasks.calls == [1, 2, 4, 5, 0, 3]
    assert preview._warm_done == set(range(6))


def test_sort_reprioritizes_pending_in_new_display_order(tmp_path):
    app = _FakeApp(tmp_path, 5)
    app.current_index = 0
    app._page_list_sort_column = None
    app._page_list_sort_descending = False
    preview = _controller(app, range(5))
    preview._schedule_warm_cache()
    assert preview._tasks.calls == [0, 1]
    preview.tree.rows = ("2", "0", "3", "1", "4")
    app._page_list_sort_column = "illustrations"
    _finish_all(preview, 10)
    assert preview._tasks.calls == [0, 1, 3, 4, 2]
    assert preview._warm_done == set(range(5))


def test_failed_scan_is_quarantined_until_identity_changes(tmp_path):
    app = _FakeApp(tmp_path, 3)
    app.current_index = 1
    preview = _controller(app, range(3), failed=(1,))
    preview._schedule_warm_cache()
    _finish_all(preview, 10)
    assert preview._tasks.calls == [1, 2, 0]
    assert len(preview._warm_done) == 3
    assert 1 in preview._worker_failures
    preview._dispatch_jobs()
    assert preview._tasks.calls == [1, 2, 0]


def test_worker_completion_exposes_no_tk_callback():
    import threading
    import time
    from picture_capture.thumbnail import tasks as jobs

    # Stub only file generation; prove worker code runs on another thread and
    # the result is delivered by polling, not a Tk call from worker thread.
    names = {}
    observed = []
    original = jobs.get_page_thumbnail
    jobs.get_page_thumbnail = lambda *_args: (
        observed.append(threading.current_thread().name)
        or Image.new("RGB", (12, 16), "red")
    )
    task = jobs.ThumbnailTasks(workers=2)
    try:
        assert task.submit(7, ("identity",), Path("."), Path("no-scan"), names) == 1
        deadline = time.monotonic() + 5
        out = []
        while time.monotonic() < deadline and not out:
            out = task.collect()
            if not out:
                time.sleep(0.005)
        assert len(out) == 1 and out[0].image.getpixel((0, 0)) == (255, 0, 0)
        assert observed and observed[0].startswith("pc-thumb")
        assert task.active == 0
    finally:
        task.shutdown()
        jobs.get_page_thumbnail = original


def test_large_warm_queue_only_visits_needed_candidates():
    from itertools import islice

    class CountingOrder(list):
        reads = 0

        def __iter__(self):
            raise AssertionError("background queue must not be eagerly enumerated")

        def __getitem__(self, index):
            self.reads += 1
            return super().__getitem__(index)

    project = SimpleNamespace(images=range(10000))
    preview = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    preview.app = SimpleNamespace(current_index=0)
    preview._visible_order = []
    preview._warm_priority_key = preview._warm_priority(project)
    preview._warm_order = CountingOrder(range(10000))
    preview._warm_done = set(range(8000))
    preview._warm_cursor = 0

    assert list(islice(preview._candidate_indices(project), 2)) == [8000, 8001]
    assert preview._warm_cursor == 8000
    preview._warm_done.update((8000, 8001))
    preview._warm_order.reads = 0
    assert list(islice(preview._candidate_indices(project), 2)) == [8002, 8003]
    assert preview._warm_order.reads <= 6

    # A completed page still needs a fresh source-identity check if visible.
    preview._visible_order = ["3", "4"]
    assert list(islice(preview._candidate_indices(project), 2)) == [3, 4]


def test_full_worker_slots_do_not_rebuild_background_queue(tmp_path, monkeypatch):
    app = _FakeApp(tmp_path, 6)
    preview = _controller(app, range(6))
    preview._schedule_warm_cache()
    assert preview._tasks.active == 2

    def unexpected(*args):
        raise AssertionError("no candidate work while worker slots are full")

    monkeypatch.setattr(preview, "_candidate_indices", unexpected)
    monkeypatch.setattr(preview, "_cache_names_for_project", unexpected)
    preview._dispatch_jobs()
    assert preview._tasks.active == 2
    assert app.jobs[-1][0] == 50  # background-only cadence
    preview._poll_job = None
    preview._visible_order = [str(preview._tasks.calls[0])]
    preview._schedule_poll()
    assert app.jobs[-1][0] == 20  # waiting for actual viewport pixels
    scheduled = len(app.jobs)
    preview._schedule_poll()
    assert len(app.jobs) == scheduled  # never stack polling callbacks

def test_viewport_candidates_defer_full_warm_order_until_needed(monkeypatch):
    from itertools import islice

    project = SimpleNamespace(images=range(10000))
    preview = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    preview.app = SimpleNamespace(current_index=12)
    preview.tree = _FakeTree(range(10000))
    preview._visible_order = ["10", "11", "12", "13"]
    preview._warm_priority_key = None
    preview._warm_order = []
    preview._warm_done = set()
    preview._warm_cursor = 0
    calls = []
    read_rows = preview.tree.get_children

    def counted_rows(parent):
        calls.append(parent)
        return read_rows(parent)

    monkeypatch.setattr(preview.tree, "get_children", counted_rows)
    # Dispatch takes two worker tickets, then pulls one more candidate
    # before noticing both slots are full.
    assert list(islice(preview._candidate_indices(project), 3)) == [12, 13, 10]
    assert calls == []
    assert preview._warm_priority_key is None

    # When the viewport cannot fill the queue, use the current sorted
    # order, including an order change after the deferred first request.
    preview.tree.rows = ("12", "42", "7", "10", "11", "13")
    preview._visible_order = ["12"]
    assert list(islice(preview._candidate_indices(project), 4)) == [12, 42, 7, 10]
    assert calls == [""]
    assert preview._warm_priority_key == preview._warm_priority(project)


def test_fully_warmed_project_reconsiders_visible_pages_without_rebuilding(monkeypatch):
    project = SimpleNamespace(images=range(10000))
    preview = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    preview.app = SimpleNamespace(current_index=8000)
    preview._visible_order = ["8001", "8000", "8002"]
    preview._warm_priority_key = None
    preview._warm_done = set(range(10000))

    def unexpected(*args):
        raise AssertionError("no background work remains")

    monkeypatch.setattr(preview, "_rebuild_warm_order", unexpected)
    assert list(preview._candidate_indices(project)) == [8000, 8002, 8001]

def test_dispatch_does_not_pull_background_candidate_after_visible_slots_fill(tmp_path, monkeypatch):
    app = _FakeApp(tmp_path, 4)
    app.current_index = 0
    preview = _controller(app, range(4))
    preview._visible_order = ["0", "1"]

    def unnecessary_rebuild(_project):
        raise AssertionError("both worker slots are already reserved")

    monkeypatch.setattr(preview, "_rebuild_warm_order", unnecessary_rebuild)
    preview._dispatch_jobs()
    assert preview._tasks.calls == [0, 1]
    assert preview._tasks.active == 2
    assert preview._warm_priority_key is None


def test_dispatch_with_one_free_slot_does_not_pull_extra_candidate(tmp_path, monkeypatch):
    app = _FakeApp(tmp_path, 4)
    app.current_index = 0
    preview = _controller(app, range(4))
    preview._visible_order = ["0", "1"]
    names = preview._cache_names_for_project()
    token = (preview._generation, preview._view_key(0))
    ticket = preview._tasks.submit(0, token, app.project.root, app.project.images[0], names)
    preview._worker_pending[0] = (ticket, token)

    def unnecessary_rebuild(_project):
        raise AssertionError("no remaining capacity")

    monkeypatch.setattr(preview, "_rebuild_warm_order", unnecessary_rebuild)
    preview._dispatch_jobs()
    assert preview._tasks.calls == [0, 1]
    assert preview._tasks.active == 2


def test_visible_page_scan_preserves_sampling_and_reduces_tk_queries():
    import tkinter as tk

    class Viewport:
        def __init__(self, row_height, offset, kind):
            self.row_height = row_height
            self.offset = offset
            self.kind = kind
            self.calls = 0
            self.box_calls = 0

        def winfo_height(self):
            return 781

        def identify_row(self, y):
            self.calls += 1
            return str((y - self.offset) // self.row_height) if y >= self.offset else ""

        def bbox(self, iid):
            self.box_calls += 1
            if self.kind == "empty":
                return ""
            if self.kind == "error":
                raise tk.TclError("not laid out")
            if self.kind == "invalid":
                return (0, 99999, 100, 1)
            return (0, self.offset + int(iid) * self.row_height, 100, self.row_height)

    for row_height in (13, 26, 88, 128):
        for offset in (-5, 0, 7, 23):
            for kind in ("valid", "empty", "error", "invalid"):
                tree = Viewport(row_height, offset, kind)
                expected = list(dict.fromkeys(
                    iid for y in [*range(0, 781, 8), 780]
                    if (iid := tree.identify_row(y))
                ))
                old_calls = tree.calls
                tree.calls = 0
                assert ui.visible_page_iids(tree) == expected
                if kind == "valid" and row_height >= 26:
                    assert tree.calls + tree.box_calls < old_calls


def test_thumbnail_worker_empty_exception_is_not_success(tmp_path, monkeypatch):
    import time
    from picture_capture.thumbnail import tasks as jobs

    def fail(*args):
        raise OSError()

    monkeypatch.setattr(jobs, "get_page_thumbnail", fail)
    pool = jobs.ThumbnailTasks(workers=1)
    try:
        assert pool.submit(0, ("identity",), tmp_path, tmp_path / "a.png", {}) == 1
        deadline = time.monotonic() + 5
        results = []
        while not results and time.monotonic() < deadline:
            results = pool.collect()
            if not results:
                time.sleep(0.005)
        assert len(results) == 1
        assert results[0].error == "OSError"
        assert results[0].image is None
        assert pool.active == 0
    finally:
        pool.shutdown()


def test_failed_visible_thumbnail_stays_failed_until_identity_changes(tmp_path, monkeypatch):
    app = _FakeApp(tmp_path, 3)
    preview = _controller(app, range(3))
    preview._visible_order = ["0"]
    app._visible_page_list_iids = lambda: ["0"]
    rows = {}
    preview.tree.item = lambda iid, **kw: rows.setdefault(iid, {}).update(kw)
    monkeypatch.setattr(preview, "_dispatch_jobs", lambda: None)
    key = preview._view_key(0)
    for error in ("", None, "bad scan"):
        preview._worker_failures.clear()
        preview._warm_done.clear()
        preview._worker_pending[0] = (1, (preview._generation, key))
        preview._tasks.pending = [ThumbnailResult(
            1, 0, (preview._generation, key), None, error
        )]
        preview._collect_results()
        assert preview._worker_pending == {}
        assert preview._worker_failures[0] == key
        assert rows["0"]["text"] == "×"
        preview._render_visible()
        assert rows["0"]["text"] == "×"

    app.project.images[0].write_bytes(b"changed identity, different length")
    assert preview._view_key(0) != key
    preview._render_visible()
    assert rows["0"]["text"] == "…"


def test_project_name_mapping_defers_path_resolution_and_is_shared(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, get_ident
    from picture_capture.thumbnail import cache

    app = _FakeApp(tmp_path, 5)
    app.project.images[0:2] = [tmp_path / "a.jpg", tmp_path / "A.png"]
    paths = tuple(app.project.images)
    expected = cache.thumbnail_name_map(paths)
    controller = _controller(app, range(5))
    caller = get_ident()
    original = cache._canonical
    accesses = []

    def observe(path):
        accesses.append((get_ident(), path))
        return original(path)

    monkeypatch.setattr(cache, "_canonical", observe)
    names = controller._cache_names_for_project()
    assert names is controller._cache_names_for_project()
    assert not accesses
    gate = Barrier(2)

    def lookup():
        gate.wait(timeout=5)
        return dict(names)

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(lookup) for _ in range(2)]
        assert [future.result(timeout=5) for future in futures] == [expected, expected]
    assert [path for _, path in accesses] == list(paths)
    assert all(thread != caller for thread, _ in accesses)
    for path in paths:
        assert cache.thumbnail_cache_path(tmp_path, path, names) == cache.thumbnail_cache_path(
            tmp_path, path, expected,
        )
    app.project = SimpleNamespace(root=tmp_path, images=[tmp_path / "other.png"])
    assert controller._cache_names_for_project() is not names


def test_thumbnail_project_switch_stops_obsolete_path_resolution(tmp_path, monkeypatch):
    from concurrent.futures import CancelledError, ThreadPoolExecutor
    from threading import Event
    from picture_capture.thumbnail import cache
    import pytest

    app = _FakeApp(tmp_path, 12)
    controller = _controller(app, range(12))
    names = controller._cache_names_for_project()
    entered, release = Event(), Event()
    observed = []
    original = cache._canonical

    def observe(path):
        observed.append(path)
        if len(observed) == 1:
            entered.set()
            assert release.wait(5)
        return original(path)

    monkeypatch.setattr(cache, "_canonical", observe)
    with ThreadPoolExecutor(max_workers=2) as workers:
        jobs = [workers.submit(dict, names) for _ in range(2)]
        try:
            assert entered.wait(5)
            app.project = SimpleNamespace(root=tmp_path, images=[tmp_path / "new.png"])
            new_names = controller._cache_names_for_project()
            assert new_names is not names
        finally:
            release.set()
        for job in jobs:
            with pytest.raises(CancelledError):
                job.result(timeout=5)
    assert len(observed) == 1
    assert list(new_names.values()) == ["new.png"]


def test_retired_thumbnail_job_releases_slot_without_labeling_live_page_as_failed(tmp_path, monkeypatch):
    app = _FakeApp(tmp_path, 3)
    preview = _controller(app, range(3))
    preview._visible_order = ["0"]
    writes = []
    preview.tree.item = lambda *args, **kwargs: writes.append((args, kwargs))
    monkeypatch.setattr(preview, "_dispatch_jobs", lambda: None)
    key = preview._view_key(0)
    preview._worker_pending[0] = (1, (preview._generation, key))
    preview._tasks.pending = [ThumbnailResult(1, 0, (preview._generation, key), None,
                                             "cancelled", cancelled=True)]
    preview._collect_results()
    assert preview._worker_pending == {}
    assert preview._worker_failures == {}
    assert preview._warm_done == set()
    assert writes == []


def test_visible_thumbnail_probes_once_then_backs_off_while_worker_is_busy(tmp_path, monkeypatch):
    app = _FakeApp(tmp_path, 6)
    preview = _controller(app, range(6))
    preview._visible_order = ["3", "4"]
    preview._dispatch_jobs()
    assert preview._tasks.active == 2
    assert app.jobs[-1][0] == 4

    monkeypatch.setattr(preview._tasks, "collect", lambda: [])
    app.jobs[-1][1]()
    assert preview._tasks.active == 2
    assert app.jobs[-1][0] == 20
    app.jobs[-1][1]()
    assert app.jobs[-1][0] == 20


def test_visible_thumbnail_replaces_pending_background_poll(tmp_path, monkeypatch):
    app = _FakeApp(tmp_path, 6)
    preview = _controller(app, range(6))
    cancelled = []
    monkeypatch.setattr(app, "after_cancel", cancelled.append)
    preview._dispatch_jobs()
    assert app.jobs[-1][0] == 50
    slow = preview._poll_job

    preview._visible_order = [str(preview._tasks.calls[0])]
    preview._dispatch_jobs()
    assert cancelled == [slow]
    assert app.jobs[-1][0] == 4
    assert preview._poll_job != slow
    timer = preview._poll_job
    preview._dispatch_jobs()
    assert preview._poll_job == timer
    assert cancelled == [slow]


def test_foreground_load_coalesces_thumbnail_retry_then_resumes_all_pages(tmp_path):
    app = _FakeApp(tmp_path, 6)
    preview = _controller(app, range(6))
    app._project_switch_committing = True
    def render():
        preview._refresh_job = None
        preview._dispatch_jobs()
    preview._render_visible = render
    preview._schedule_warm_cache()
    preview._dispatch_jobs()
    assert preview._tasks.calls == []
    assert len(app.jobs) == 1 and app.jobs[0][0] == 120
    assert preview._refresh_job is not None

    app._project_switch_committing = False
    app.jobs[0][1]()
    assert preview._tasks.calls == [3, 4]
    _finish_all(preview, 10)
    assert preview._warm_done == set(range(6))
    assert not preview._tasks.pending


def test_initial_review_pauses_new_thumbnail_submissions_without_holding_results(tmp_path):
    app = _FakeApp(tmp_path, 6)
    preview = _controller(app, range(6))
    preview._schedule_warm_cache()
    assert preview._tasks.calls == [3, 4]
    active = {"review-initial"}
    app._ui_worker_key_active = active.__contains__
    app.review_window = SimpleNamespace(vars=[], _review_render_worker_key="review-initial",
                                       _prefetch_closed=False)
    preview._collect_results()
    assert preview._warm_done == {3, 4}
    assert preview._tasks.calls == [3, 4]
    assert preview._refresh_job is not None
    assert any(delay == 48 for delay, _ in app.jobs)
    app.review_window.vars = [object()]
    preview._dispatch_jobs()
    assert preview._tasks.calls == [3, 4, 5, 0]
    _finish_all(preview, 10)
    assert preview._warm_done == set(range(6))


def test_page_worker_or_closed_review_cannot_starve_thumbnail_queue(tmp_path):
    app = _FakeApp(tmp_path, 6)
    preview = _controller(app, range(6))
    active = {"page-load", "review-initial"}
    app._ui_worker_key_active = active.__contains__
    app.review_window = SimpleNamespace(vars=[], _review_render_worker_key="review-initial",
                                       _prefetch_closed=True)
    preview._dispatch_jobs()
    assert not preview._tasks.calls
    active.remove("page-load")
    preview._dispatch_jobs()
    assert preview._tasks.calls == [3, 4]
    _finish_all(preview, 10)
    assert preview._warm_done == set(range(6))


def test_foreground_thumbnail_retry_is_cancelled_by_generation_clear(tmp_path):
    app = _FakeApp(tmp_path, 6)
    preview = _controller(app, range(6))
    cancelled = []
    app.after_cancel = cancelled.append
    app._project_switch_committing = True
    preview._dispatch_jobs()
    retry = preview._refresh_job
    assert retry is not None and not preview._tasks.calls
    preview._clear_images()
    assert retry in cancelled and preview._refresh_job is None
    assert not preview._tasks.calls and preview._generation == 1


def test_thumbnail_completion_requires_registered_ticket_and_identity(tmp_path, monkeypatch):
    app = _FakeApp(tmp_path, 3)
    preview = _controller(app, range(3))
    preview._visible_order = ["0"]
    writes = []
    preview.tree.item = lambda *args, **kwargs: writes.append((args, kwargs))
    monkeypatch.setattr(preview, "_dispatch_jobs", lambda: None)
    key = preview._view_key(0)
    token = (preview._generation, key)
    for pending, ticket, identity, expected_pending in (
        (None, 1, token, {}),
        ((2, token), 1, token, {0: (2, token)}),
        ((2, (preview._generation, ("other",))), 2, token, {}),
    ):
        preview._worker_pending = {} if pending is None else {0: pending}
        preview._tasks.pending = [ThumbnailResult(ticket, 0, identity, None, "old failure")]
        preview._collect_results()
        assert preview._worker_pending == expected_pending
        assert preview._worker_failures == {}
        assert preview._warm_done == set()
        assert writes == []

    preview._worker_pending = {0: (3, token)}
    preview._tasks.pending = [ThumbnailResult(3, 0, token, None, "live failure")]
    preview._collect_results()
    assert preview._worker_pending == {}
    assert preview._worker_failures == {0: key}
    assert preview._warm_done == {0}
    assert len(writes) == 1
    preview._tasks.pending = [ThumbnailResult(3, 0, token, None, "duplicate")]
    preview._collect_results()
    assert len(writes) == 1
