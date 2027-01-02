"""Interactive delivery uses a short cadence without busy-polling idle Tk."""
import queue
import traceback
from types import SimpleNamespace

import pytest

from picture_capture.ui import background_job_runtime as runtime


@pytest.mark.parametrize("key,initial,ongoing", [
    ("project-load", 8, 8),
    ("page-load", 8, 8),
    ("review-render-123", 8, 8),
    ("review-render-123-height-1", 8, 8),
    ("focused-filter-render-123", 8, 8),
    ("focused-filter-prefetch-123", 40, 60),
    ("focused-filter-scan-rest-123", 40, 60),
    ("focused-filter-save-123", 40, 60),
    ("review-reference-index-123", 20, 20),
    ("batch-ocr", 40, 60),
])
def test_foreground_delivery_cadence_and_idle_retirement(key, initial, ongoing):
    calls, workers, delivered = [], [], []

    def after(delay, callback):
        calls.append(delay)
        return f"poll-{len(calls)}"

    ui = SimpleNamespace(
        _ui_worker_shutdown=False, _ui_close_requested=False,
        _ui_worker_handlers={}, _ui_worker_generations={}, _ui_worker_active=set(),
        _ui_worker_close_wait=set(), _ui_worker_queue=queue.Queue(),
        _ui_worker_poll_job=None, after=after, _poll_ui_worker_queue=lambda: None,
    )
    threads = SimpleNamespace(Thread=lambda target, **kw: SimpleNamespace(
        start=lambda: workers.append(target)))
    tk = SimpleNamespace(TclError=RuntimeError)
    deps = dict(threading=threads, traceback=traceback, queue=queue, tk=tk)
    runtime.start_ui_worker(ui, key, lambda: "done", delivered.append, deps=deps)
    assert calls == [initial]
    runtime.poll_ui_worker_queue(ui, deps=deps)
    assert calls == [initial, ongoing] and not delivered
    workers[0]()
    runtime.poll_ui_worker_queue(ui, deps=deps)
    assert delivered == ["done"]
    assert calls == [initial, ongoing], "no idle polling after delivery"
    assert ui._ui_worker_poll_job is None


@pytest.mark.parametrize("retired", ["page-load", "focused-filter-render-123"])
def test_stale_foreground_worker_does_not_accelerate_unrelated_polling(retired):
    calls = []
    ui = SimpleNamespace(
        _ui_worker_shutdown=False, _ui_close_requested=False,
        _ui_worker_handlers={("batch-ocr", 1): (lambda *_: None, None)},
        _ui_worker_generations={"batch-ocr": 1, retired: 2},
        _ui_worker_active={(retired, 1), ("batch-ocr", 1)},
        _ui_worker_close_wait=set(), _ui_worker_queue=queue.Queue(),
        _ui_worker_poll_job="old",
        after=lambda delay, callback: calls.append(delay) or "next",
        _poll_ui_worker_queue=lambda: None,
    )
    runtime.poll_ui_worker_queue(ui, deps={
        "tk": SimpleNamespace(TclError=RuntimeError), "queue": queue, "traceback": traceback,
    })
    assert calls == [60]


@pytest.mark.parametrize("reverse", [False, True])
def test_reference_poll_never_slows_foreground_crop_delivery(reverse):
    keys = [("review-reference-index-123", 1), ("review-render-123", 1)]
    if reverse:
        keys.reverse()
    assert runtime._worker_poll_delay(keys, 60) == 8
    assert runtime._worker_poll_delay([("review-reference-index-123", 1)], 60) == 20
    assert runtime._worker_poll_delay([("batch-ocr", 1)], 60) == 60
