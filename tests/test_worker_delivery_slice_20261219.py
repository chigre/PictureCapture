"""The Tk delivery loop yields between terminals, retaining durable ownership."""
import queue
import traceback
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui import background_job_runtime as runtime


def scene(monkeypatch, count, cost, *, close=False, stale=False):
    clock=[0.]
    monkeypatch.setattr(runtime,"monotonic",lambda:clock[0])
    calls,timers=[],[]
    app=NS(_ui_worker_poll_job=None,_ui_worker_shutdown=False,
           _ui_close_requested=close,_ui_worker_queue=queue.Queue(),
           _ui_worker_handlers={},_ui_worker_active=set(),
           _ui_worker_generations={},_ui_worker_close_wait=set(),
           image=None)
    def after(delay,callback):
        timers.append((delay,callback))
        return str(len(timers))
    app.after=after
    app.after_idle=lambda callback:after(None,callback)
    app.on_close=lambda:calls.append("closed")
    deps=dict(tk=NS(TclError=RuntimeError),queue=queue,traceback=traceback)
    app._poll_ui_worker_queue=lambda:runtime.poll_ui_worker_queue(app,deps=deps)
    for i in range(count):
        key=f"durable-save-{i}"
        token=(key,1)
        app._ui_worker_generations[key]=2 if stale else 1
        app._ui_worker_active.add(token)
        app._ui_worker_close_wait.add(token)
        def done(value):
            calls.append(value)
            clock[0]+=cost
        app._ui_worker_handlers[token]=(done,None)
        app._ui_worker_queue.put(("done",key,1,i,None,None))
    return app,clock,calls,timers,deps


@pytest.mark.parametrize("cost,first",[(.007,2),(.020,1),(0.,48)])
def test_slice_yields_after_complete_delivery_and_keeps_pending_writes(monkeypatch,cost,first):
    app,clock,calls,timers,deps=scene(monkeypatch,60,cost)
    runtime.poll_ui_worker_queue(app,deps=deps)
    assert calls==list(range(first))
    assert len(app._ui_worker_close_wait)==60-first
    assert len(app._ui_worker_active)==60-first
    assert app._ui_worker_queue.qsize()==60-first
    assert timers[0][0]==8
    while app._ui_worker_poll_job is not None:
        timers[-1][1]()
    assert calls==list(range(60))
    assert not app._ui_worker_close_wait and not app._ui_worker_active
    assert app._ui_worker_queue.empty()


def test_expensive_last_delivery_does_not_create_idle_poll(monkeypatch):
    app,clock,calls,timers,deps=scene(monkeypatch,1,.020)
    runtime.poll_ui_worker_queue(app,deps=deps)
    assert calls==[0]
    assert timers==[] and app._ui_worker_poll_job is None


def test_stale_terminals_still_retire_durable_tokens_when_sliced(monkeypatch):
    app,clock,calls,timers,deps=scene(monkeypatch,60,0.,stale=True)
    runtime.poll_ui_worker_queue(app,deps=deps)
    assert calls==[] and len(app._ui_worker_close_wait)==12
    timers[0][1]()
    assert calls==[] and not app._ui_worker_close_wait


def test_close_waits_for_every_terminal_across_slices(monkeypatch):
    app,clock,calls,timers,deps=scene(monkeypatch,60,0.,close=True)
    runtime.poll_ui_worker_queue(app,deps=deps)
    assert len(app._ui_worker_close_wait)==12
    assert calls==[] and timers[0][0]==8
    timers[0][1]()
    assert not app._ui_worker_close_wait
    assert timers[-1][0] is None and calls==[]
    timers[-1][1]()
    assert calls==["closed"]
