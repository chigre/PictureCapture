"""An interactive dispatch may advance a slow poll without losing durable work."""
from types import SimpleNamespace as NS
import queue
import traceback

import pytest

from picture_capture.ui import background_job_runtime as runtime


def harness(monkeypatch, *, reused=False, fail_cancel=False):
    now = [0.0]
    monkeypatch.setattr(runtime, "monotonic", lambda: now[0])
    callbacks, workers, cancels, delivered = [], [], [], []
    app = NS(_ui_worker_shutdown=False, _ui_close_requested=False,
             _ui_worker_handlers={}, _ui_worker_generations={}, _ui_worker_active=set(),
             _ui_worker_close_wait=set(), _ui_worker_queue=queue.Queue(),
             _ui_worker_poll_job=None)
    def after(delay, callback):
        callbacks.append((delay, callback))
        return "reused" if reused else str(len(callbacks))
    def cancel(job):
        cancels.append(job)
        if fail_cancel:
            raise RuntimeError("cancel refused")
    app.after, app.after_cancel = after, cancel
    deps = dict(threading=NS(Thread=lambda target, **kw:NS(start=lambda:workers.append(target))),
                traceback=traceback, queue=queue, tk=NS(TclError=RuntimeError))
    app._poll_ui_worker_queue = lambda:runtime.poll_ui_worker_queue(app,deps=deps)
    def start(key, durable=False):
        return runtime.start_ui_worker(app,key,lambda:key,delivered.append,
                                       wait_on_close=durable,deps=deps)
    return app, now, callbacks, workers, cancels, delivered, start


@pytest.mark.parametrize("key", ["page-load","project-load","review-render-123",
                                "focused-filter-render-123"])
@pytest.mark.parametrize("reused,fail_cancel", [(False,False),(True,False),(False,True)])
def test_foreground_advances_poll_without_stealing_durable_completion(monkeypatch,key,reused,fail_cancel):
    app,now,callbacks,workers,cancels,delivered,start=harness(monkeypatch,reused=reused,fail_cancel=fail_cancel)
    start("durable-save",True)
    callbacks[0][1]()  # empty initial poll -> 60 ms background cadence
    assert [delay for delay,_ in callbacks]==[40,60]
    now[0]=0.010
    start(key)
    assert [delay for delay,_ in callbacks]==[40,60,8]
    assert app._ui_worker_close_wait=={("durable-save",1)}
    current=app._ui_worker_poll_job
    workers[0]()
    workers[1]()
    callbacks[1][1]()  # retired timer, including cancel failure or reused handle
    assert delivered==[] and app._ui_worker_poll_job==current
    callbacks[2][1]()
    callbacks[2][1]()  # duplicate notification is harmless
    assert delivered==["durable-save",key]
    assert not app._ui_worker_close_wait and not app._ui_worker_active
    assert app._ui_worker_poll_job is None and len(callbacks)==3
    assert cancels==([] if reused else ["2"])


def test_earlier_timer_registration_failure_preserves_old_poll_and_writer(monkeypatch):
    app,now,callbacks,workers,cancels,delivered,start=harness(monkeypatch)
    start("durable-save",True)
    accepted=app._ui_worker_poll_job
    owner=app._ui_worker_poll_owner
    def refuse(*args):
        raise RuntimeError("faster poll refused")
    app.after=refuse
    start("page-load")
    assert app._ui_worker_poll_job==accepted and app._ui_worker_poll_owner is owner
    assert not cancels and len(workers)==2
    for work in workers:
        work()
    callbacks[0][1]()
    assert delivered==["durable-save","page-load"]
    assert not app._ui_worker_close_wait


@pytest.mark.parametrize("second,elapsed", [("page-load",.035),("focused-filter-prefetch-123",.001)])
def test_imminent_or_noninteractive_poll_is_not_replaced(monkeypatch,second,elapsed):
    app,now,callbacks,workers,cancels,delivered,start=harness(monkeypatch)
    start("durable-save",True)
    now[0]=elapsed
    start(second)
    assert [delay for delay,_ in callbacks]==[40]
    assert cancels==[]
    for work in workers:
        work()
    callbacks[0][1]()
    assert delivered==["durable-save",second]


def test_interactive_poll_does_not_replace_already_earlier_interactive_observer(monkeypatch):
    app,now,callbacks,workers,cancels,delivered,start=harness(monkeypatch)
    start("page-load")
    now[0]=.004
    start("review-render-123")
    assert [delay for delay,_ in callbacks]==[8]
    assert not cancels
    for work in workers:
        work()
    callbacks[0][1]()
    assert delivered==["page-load","review-render-123"]
    assert app._ui_worker_poll_job is None


def test_reference_advances_background_poll_but_yields_to_crop(monkeypatch):
    app, now, callbacks, workers, cancels, delivered, start = harness(monkeypatch)
    start("durable-save", True)
    now[0] = .005
    start("review-reference-index-123")
    assert [delay for delay, _ in callbacks] == [40, 20]
    now[0] = .010
    start("review-render-123")
    assert [delay for delay, _ in callbacks] == [40, 20, 8]
    for work in workers:
        work()
    callbacks[0][1]()
    callbacks[1][1]()
    assert not delivered and app._ui_worker_close_wait
    callbacks[2][1]()
    assert delivered == ["durable-save", "review-reference-index-123", "review-render-123"]
    assert not app._ui_worker_close_wait and not app._ui_worker_active
