"""Batch launch and process-pool failure safety; no native OCR or Tk required."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import replace
import multiprocessing
import os
import queue
import threading
import traceback
from types import SimpleNamespace
from tkinter import TclError

import pytest

from picture_capture.ui import batch_workflow as owner


def scene():
    events = []
    messages = []
    var = SimpleNamespace(set=messages.append)
    button = SimpleNamespace(configure=lambda **kw: None)
    app = SimpleNamespace(
        _batch_active=False, _ui_close_requested=False,
        _batch_state_lock=threading.Lock(), _batch_page_states={},
        _batch_pause_event=threading.Event(), _batch_stop_event=threading.Event(),
        _batch_queue=queue.Queue(), _batch_poll_job=None, _batch_thread=None,
        batch_progress_var=var, batch_text_var=var, status_var=var,
        batch_progress=button, batch_pause_button=button, batch_stop_button=button,
        batch_bar=SimpleNamespace(winfo_manager=lambda: True),
        _ui_worker_key_active=lambda _: False, _flush_deferred_page_save=lambda: None,
        _update_page_row=lambda _: None, _poll_batch_queue=lambda: None,
        after=lambda *_: events.append("poll") or "poll-id",
        after_cancel=lambda _: events.append("cancel-poll"),
    )
    deps = owner.BatchWorkflowDeps(
        FIRST_COMPLETED=FIRST_COMPLETED, ProcessPoolExecutor=ThreadPoolExecutor,
        wait=wait, os=os, queue=queue, threading=threading,
        multiprocessing=multiprocessing, traceback=traceback,
        tk=SimpleNamespace(TclError=TclError), messagebox=SimpleNamespace(),
        resolve_crop_worker_count=lambda _: 2,
    )
    return app, deps, events, messages


@pytest.mark.parametrize("parallel", [False, True])
@pytest.mark.parametrize("failure", ["poll", "constructor", "start"])
def test_launch_failure_never_starts_writer_and_can_retry(parallel, failure):
    app, deps, events, messages = scene()

    def reject(*args, **kwargs):
        raise RuntimeError("synthetic launch failure")

    if failure == "poll":
        app.after = reject
    elif failure == "constructor":
        deps = replace(deps, threading=SimpleNamespace(Thread=reject))
    else:
        deps = replace(deps, threading=SimpleNamespace(
            Thread=lambda **kw: SimpleNamespace(start=reject),
        ))

    def worker(*args):
        events.append("write")

    if parallel:
        accepted = owner._start_parallel_batch_task(
            deps, app, "parallel", [0, 1], worker, lambda i, *_: (i,),
            max_workers=2, foreground_page_edit=True,
        )
    else:
        accepted = owner._start_batch_task(
            deps, app, "serial", [0, 1], worker, foreground_page_edit=True,
        )
    assert accepted is False
    assert not app._batch_active and app._batch_thread is None
    assert app._batch_poll_job is None and not app._batch_page_states
    assert not app._batch_allow_pdic_edits
    assert "write" not in events and "未能启动" in messages[-1]
    if failure != "poll":
        assert events == ["poll", "cancel-poll"]

    app.after = lambda *_: "retry-poll"
    deps = replace(deps, threading=threading)
    assert owner._start_batch_task(deps, app, "retry", [0], lambda *_: 1)
    app._batch_thread.join(5)
    assert not app._batch_thread.is_alive()
    assert list(app._batch_queue.queue)[-1][0] == "done"


@pytest.mark.parametrize("failure", ["context", "cpu", "gpu", "worker", "success"])
def test_terminal_event_waits_for_pool_shutdown(failure):
    app, deps, events, _ = scene()
    shutdown_entered = threading.Event()
    shutdown_release = threading.Event()

    class Executor:
        def __init__(self, max_workers, mp_context):
            self.name = "gpu" if max_workers == 1 else "cpu"
            if self.name == failure:
                raise RuntimeError("executor initialization failed")
            self.pool = ThreadPoolExecutor(max_workers=max_workers)

        def submit(self, fn, *args):
            return self.pool.submit(fn, *args)

        def shutdown(self, *, wait, cancel_futures):
            events.append("shutdown-" + self.name)
            shutdown_entered.set()
            assert shutdown_release.wait(5)
            self.pool.shutdown(wait=wait, cancel_futures=cancel_futures)

    def worker(value, prepared):
        if failure == "worker":
            raise RuntimeError("page write failed")
        return value + prepared

    def bad_context(_):
        raise RuntimeError("context failure")

    deps = replace(deps, ProcessPoolExecutor=Executor,
                   multiprocessing=SimpleNamespace(get_context=bad_context)
                   if failure == "context" else multiprocessing)
    assert owner._start_parallel_batch_task(
        deps, app, "parallel", [0, 1], worker, lambda i, *_: (i,),
        max_workers=2, gpu_preflight_func=lambda i: i,
        gpu_job_builder=lambda i, *_: (i,),
    )
    try:
        if failure not in ("context", "cpu"):
            assert shutdown_entered.wait(5)
            assert not any(e[0] in ("done", "error") for e in list(app._batch_queue.queue))
            assert app._batch_active
    finally:
        shutdown_release.set()
    app._batch_thread.join(5)
    assert not app._batch_thread.is_alive()
    terminal = [e for e in list(app._batch_queue.queue) if e[0] in ("done", "error")]
    assert len(terminal) == 1
    assert terminal[0][0] == ("done" if failure == "success" else "error")
    if failure in ("worker", "success"):
        assert events[-2:] == ["shutdown-cpu", "shutdown-gpu"]
    elif failure == "gpu":
        assert events[-1] == "shutdown-cpu"


def test_stop_cannot_be_repaused():
    app, deps, _, _ = scene()
    app._batch_active = True
    app._batch_title = "batch"
    owner._request_batch_stop(deps, app)
    owner._toggle_batch_pause(deps, app)
    assert app._batch_stop_event.is_set()
    assert app._batch_pause_event.is_set()


@pytest.mark.parametrize("reload_ok", [False, True])
def test_failed_foreground_batch_cancels_close_and_fences_stale_page(reload_ok):
    app, deps, events, messages = scene()
    from pathlib import Path
    page = Path("synthetic.png")
    app.current_page = page
    app.current_index = 0
    app._batch_active = True
    app._batch_foreground_pages = True
    app._batch_page_states = {0: "processing"}
    app._batch_on_done = lambda *args: events.append("callback")
    app._batch_title = "failed foreground"
    app._batch_close_after_stop = True
    app._batch_refresh_page_quality = False
    app._hide_batch_bar_if_idle = lambda: None
    app.after_idle = lambda fn: events.append("close")
    app.on_close = lambda: events.append("closed")
    app.show_error = lambda *args: events.append("error")

    def reload(index, *, skip_current_save):
        assert app._batch_active and app._batch_finishing
        assert skip_current_save and index == 0
        assert app._batch_reload_required_page == page
        events.append("reload")
        if reload_ok:
            app._batch_reload_required_page = None
            return None
        return False

    app.load_page = reload
    owner._finish_batch_task(deps, app, 0, 2, True, [], (RuntimeError("failed"), "trace"))
    assert not app._batch_active and not app._batch_finishing
    assert not app._batch_close_after_stop
    assert app._batch_reload_required_page == (None if reload_ok else page)
    assert events[:3] == ["reload", "error", "callback"]
    assert "close" not in events and "closed" not in events
    assert "已取消自动退出" in messages[-1]


def test_completion_callback_cannot_start_another_batch():
    app, deps, events, messages = scene()
    app._batch_active = True
    app._batch_foreground_pages = False
    app._batch_title = "old"
    app._batch_close_after_stop = False
    app._batch_refresh_page_quality = False
    app._hide_batch_bar_if_idle = lambda: None
    app._batch_on_done = lambda *args: events.append(
        owner._start_batch_task(deps, app, "new", [0], lambda *_: 1)
    )
    owner._finish_batch_task(deps, app, 1, 1, False, [1], None)
    assert events[0] is False
    assert not app._batch_finishing and not app._batch_active
    assert app._batch_thread is None


@pytest.mark.parametrize("parallel", [False, True])
@pytest.mark.parametrize("reload_ok", [False, True])
def test_committed_worker_page_stays_readonly_until_tk_acknowledges(parallel, reload_ok):
    from pathlib import Path
    app, deps, _, _ = scene()
    app.current_index = 0
    app.current_page = Path("page.png")
    app._foreground_batch_state = lambda i: owner._foreground_batch_state(deps, app, i)
    if parallel:
        class Pool(ThreadPoolExecutor):
            def __init__(self, max_workers, mp_context):
                super().__init__(max_workers=max_workers)
        deps = replace(deps, ProcessPoolExecutor=Pool)
        assert owner._start_parallel_batch_task(
            deps, app, "parallel", [0], lambda i: i, lambda i, *_: (i,),
            foreground_page_edit=True, isolate_worker=True,
        )
    else:
        assert owner._start_batch_task(deps, app, "serial", [0], lambda i, *_: i,
                                       foreground_page_edit=True)
    app._batch_thread.join(5)
    assert not app._batch_thread.is_alive()
    assert app._batch_page_states[0] == "committed"
    assert app._foreground_batch_state(0) == "processing"
    assert not owner._claim_page_for_manual_edit(deps, app)
    assert not owner._can_save_current_during_batch_navigation(deps, app)

    def reload(index, *, skip_current_save):
        assert index == 0 and skip_current_save
        assert app._batch_reload_required_page == app.current_page
        assert not owner._claim_page_for_manual_edit(deps, app)
        if reload_ok:
            app._batch_reload_required_page = None
        else:
            return False

    app.load_page = reload
    owner._acknowledge_foreground_result(app, 0)
    assert app._batch_page_states[0] == "done"
    assert owner._claim_page_for_manual_edit(deps, app) is reload_ok
    assert app._batch_reload_required_page == (None if reload_ok else app.current_page)


def test_noncurrent_committed_page_acknowledges_without_reloading():
    app, deps, _, _ = scene()
    app.current_index = 0
    app._batch_page_states = {1: "committed"}
    owner._acknowledge_foreground_result(app, 1)
    assert app._batch_page_states == {1: "done"}
