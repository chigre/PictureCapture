"""Digest integrity and bounded first-editor priority without Tk access on workers."""
import hashlib
import io
from threading import Event, Thread
from types import SimpleNamespace

import pytest

from picture_capture.runtime import source_file_stamp as stamp
from picture_capture.ui import review_initial_priority as priority


@pytest.mark.parametrize("length", [0, 1, 262143, 262144, 262145, 1048576, 1048581, 3000017])
def test_native_digest_reads_all_bytes_and_rewinds(tmp_path, length):
    data = (bytes(range(256)) * (length // 256 + 1))[:length]
    path = tmp_path / "scan.bin"
    path.write_bytes(data)
    with path.open("rb") as stream:
        stream.seek(length // 2)
        expected = stamp.source_file_stamp(stream)
        seen = []
        result = stamp.source_stream_digest(stream, stamp=lambda f: seen.append(f) or expected)
        assert result == (expected, hashlib.sha256(data).digest())
        assert seen == [stream, stream]
        assert stream.tell() == 0
        assert stream.read(3) == data[:3]
    assert stamp.source_file_digest(path) == (expected, hashlib.sha256(data).digest())


def test_native_digest_uses_buffered_path_and_rejects_changed_stamp(tmp_path, monkeypatch):
    path = tmp_path / "scan.bin"
    path.write_bytes(b"source")
    native = stamp.file_digest
    calls = []
    monkeypatch.setattr(stamp, "file_digest", lambda stream, algorithm: calls.append(stream) or native(stream, algorithm))
    with path.open("rb") as stream:
        versions = iter([(1,), (2,)])
        with pytest.raises(OSError, match="源图已变化"):
            stamp.source_stream_digest(stream, stamp=lambda _: next(versions))
        assert calls == [stream]


def test_custom_reader_preserves_read_contract(monkeypatch):
    class Reader(io.BytesIO):
        def readinto(self, *args):
            pytest.fail("custom stream must retain its read implementation")
    monkeypatch.setattr(stamp, "file_digest", lambda *args: pytest.fail("native digest only"))
    with Reader(b"abc") as stream:
        assert stamp.source_stream_digest(stream, stamp=lambda _: (1,)) == ((1,), hashlib.sha256(b"abc").digest())
        assert stream.tell() == 0


def test_priority_release_is_shared_with_worker():
    view = SimpleNamespace()
    priority.begin_initial_crop_priority(view)
    gate = view._initial_crop_priority
    ready = Event()
    started = Event()
    def run():
        started.set()
        priority.wait_initial_crop_priority(gate, lambda: False)
        ready.set()
    thread = Thread(target=run)
    thread.start()
    try:
        assert started.wait(2)
        priority.release_initial_crop_priority(view)
        assert ready.wait(2)
        assert gate[0].is_set()
        assert not hasattr(view, "_initial_crop_priority")
    finally:
        priority.release_initial_crop_priority(view)
        thread.join(2)
    assert not thread.is_alive()


def test_priority_uses_one_absolute_deadline_and_bounded_waits(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(priority, "monotonic", lambda: clock[0])
    class FakeEvent:
        waits = []
        def is_set(self):
            return False
        def wait(self, timeout):
            self.waits.append(timeout)
            clock[0] += timeout
    event = FakeEvent()
    gate = (event, 10.35)
    priority.wait_initial_crop_priority(gate, lambda: False)
    assert clock[0] == pytest.approx(10.35)
    assert all(0 < value <= 0.025 for value in event.waits)
    count = len(event.waits)
    priority.wait_initial_crop_priority(gate, lambda: False)
    assert len(event.waits) == count


def test_priority_cancel_before_or_during_wait(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(priority, "monotonic", lambda: clock[0])
    cancel = Event()
    class FakeEvent:
        waits = []
        def is_set(self):
            return False
        def wait(self, timeout):
            self.waits.append(timeout)
            clock[0] += timeout
            cancel.set()
    event = FakeEvent()
    priority.wait_initial_crop_priority((event, 10.35), cancel.is_set)
    assert len(event.waits) == 1
    priority.wait_initial_crop_priority((event, 10.35), cancel.is_set)
    assert len(event.waits) == 1
    priority.wait_initial_crop_priority(None, cancel.is_set)


@pytest.mark.parametrize("active", [False, True])
def test_initial_layout_reserves_before_dispatch_and_releases_without_worker(active):
    import tkinter as tk
    from picture_capture.ui import review_layout_events as layout

    events = []
    view = SimpleNamespace(winfo_exists=lambda: True, _fit_review_left_pane_to_toolbar=lambda: None,
                           update_idletasks=lambda: None, _review_auto_zoom_job=None,
                           _review_image_area_width=lambda: 650)
    def dispatch(**kw):
        assert kw == {"focus_index": 0}
        gate = view._initial_crop_priority
        assert not gate[0].is_set()
        events.append(gate)
        if active:
            view._review_render_cancel = Event()
    def refresh():
        assert events
        assert events[0][0].is_set() is not active
    view._request_render_rows = dispatch
    view.refresh_wordslist_display = refresh
    layout._initialize_review_layout_and_rows(view, deps={"tk": tk})
    assert view._review_auto_zoom_width == 650
    priority.release_initial_crop_priority(view)
    assert events[0][0].is_set()


def test_initial_crop_reservation_has_one_bounded_deadline(monkeypatch):
    monkeypatch.setattr(priority, "monotonic", lambda: 100.0)
    view = SimpleNamespace()
    priority.begin_initial_crop_priority(view)
    assert view._initial_crop_priority[1] == pytest.approx(100.8)
    priority.release_initial_crop_priority(view)


@pytest.mark.parametrize("change", ["none", "project", "page", "index", "closed", "focused", "superseded"])
def test_first_adjacent_prefetch_only_launches_for_live_initial_editor(change):
    parent = SimpleNamespace(project=object(), current_page="a.png", current_index=0)
    jobs, calls = [], []
    view = SimpleNamespace(parent=parent, _initial_crop_priority=(object(), 1),
                           after=lambda delay, callback: jobs.append((delay, callback)))
    priority.schedule_after_first_editor(view, lambda: calls.append("initial"))
    assert len(jobs) == 1 and jobs[0][0] == 100 and not calls
    if change == "project":
        parent.project = object()
    elif change == "page":
        parent.current_page = "b.png"
    elif change == "index":
        parent.current_index = 1
    elif change == "closed":
        view._prefetch_closed = True
    elif change == "focused":
        view._filter_rows_active = True
    elif change == "superseded":
        del view._initial_crop_priority
        priority.schedule_after_first_editor(view, lambda: calls.append("new"))
    jobs[0][1]()
    assert calls == (["initial"] if change == "none" else ["new"] if change == "superseded" else [])
    assert not hasattr(view, "_initial_adjacent_owner")


@pytest.mark.parametrize("painted", [True, False])
def test_initial_editor_settle_is_bounded_and_failure_releases_immediately(monkeypatch, painted):
    monkeypatch.setattr(priority, "monotonic", lambda: 100.0)
    jobs = []
    view = SimpleNamespace(after=lambda delay, cb: jobs.append((delay, cb)))
    priority.begin_initial_crop_priority(view)
    gate = view._initial_crop_priority
    priority.finish_initial_crop_priority(view, painted=painted)
    if painted:
        assert not gate[0].is_set() and jobs[0][0] == 75
        jobs[0][1]()
    else:
        assert jobs == []
    assert gate[0].is_set() and not hasattr(view, "_initial_crop_priority")


def test_initial_editor_settle_never_extends_absolute_deadline_or_releases_newer_owner(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(priority, "monotonic", lambda: clock[0])
    jobs = []
    view = SimpleNamespace(after=lambda delay, cb: jobs.append((delay, cb)))
    priority.begin_initial_crop_priority(view)
    old = view._initial_crop_priority
    clock[0] = 100.78
    priority.finish_initial_crop_priority(view, painted=True)
    assert 0 < jobs[0][0] <= 20
    priority.begin_initial_crop_priority(view)
    new = view._initial_crop_priority
    assert old[0].is_set()
    jobs[0][1]()
    assert view._initial_crop_priority is new and not new[0].is_set()
    priority.release_initial_crop_priority(view)


def test_initial_editor_settle_releases_when_scheduler_refuses(monkeypatch):
    monkeypatch.setattr(priority, "monotonic", lambda: 100.0)
    def refuse(*args):
        raise RuntimeError("closed interpreter")
    view = SimpleNamespace(after=refuse)
    priority.begin_initial_crop_priority(view)
    gate = view._initial_crop_priority
    priority.finish_initial_crop_priority(view, painted=True)
    assert gate[0].is_set()
