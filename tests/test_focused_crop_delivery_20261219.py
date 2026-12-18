"""Explicit native crop ownership across launch and stale-result boundaries."""
from contextlib import ExitStack
import queue
import traceback
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.ui import background_job_runtime as runtime
from picture_capture.ui import focused_crop_cache as cache
from picture_capture.ui.focused_crop_delivery import (
    OwnedFocusedCropPayload, discard_focused_crop_payload, offer_focused_crop_payload,
)
from picture_capture.ui.readonly_worker_launch import dispatch_readonly_ui_worker


@pytest.fixture
def make():
    with ExitStack() as stack:
        def payload(owned=True):
            crop = stack.enter_context(Image.new("RGB",(8,8),"red"))
            values = ([crop,crop], 1.0, [(1,1),(1,2)])
            return OwnedFocusedCropPayload(values) if owned else values
        yield payload


def assert_closed(payload):
    with pytest.raises(ValueError,match="closed"):
        payload[0][0].getpixel((0,0))


def assert_live(payload):
    assert payload[0][0].getpixel((0,0)) == (255,0,0)


@pytest.mark.parametrize("scenario", ["private","borrowed","offered"])
def test_discard_only_closes_private_unoffered_pixels(make,scenario):
    payload=make(scenario!="borrowed")
    assert isinstance(payload,tuple)
    assert cache.focused_payload_pixel_bytes(payload)==512
    if scenario=="offered":
        offer_focused_crop_payload(payload)
    discard_focused_crop_payload(payload)
    discard_focused_crop_payload(payload)
    (assert_closed if scenario=="private" else assert_live)(payload)


@pytest.mark.parametrize("scenario", ["refuse","raise","early_duplicate","failed_then_done","late_after_refusal","accepted_duplicate"])
def test_launch_barrier_disposes_only_rejected_native_deliveries(make,scenario):
    first,second=make(),make()
    calls,errors=[],[]
    saved=[]
    def start(key,worker,done,failed):
        saved.append(done)
        if scenario=="late_after_refusal":
            return -1
        if scenario=="failed_then_done":
            failed(None,None)
            done(first)
            return 1
        done(first)
        if scenario=="refuse":
            return -1
        if scenario=="raise":
            raise RuntimeError("synthetic refusal")
        if scenario=="early_duplicate":
            done(first)
            done(second)
        return 1
    def accept(payload):
        offer_focused_crop_payload(payload)
        calls.append(payload)
    accepted=dispatch_readonly_ui_worker(start,"key",lambda:None,accept,
                lambda *args:errors.append(args),on_discard=discard_focused_crop_payload)
    if scenario in ("refuse","raise","late_after_refusal"):
        assert not accepted and not calls and len(errors)==1
        if scenario=="late_after_refusal":
            saved[0](first)
        assert_closed(first)
    elif scenario=="failed_then_done":
        assert accepted and not calls and len(errors)==1
        assert_closed(first)
    else:
        assert accepted and calls==[first] and not errors
        if scenario=="accepted_duplicate":
            saved[0](first)
            saved[0](second)
        assert_live(first)
        assert_closed(second)


@pytest.mark.parametrize("kind",["render","prefetch"])
@pytest.mark.parametrize("owned",[False,True])
def test_runtime_releases_stale_native_focused_results_only(make,kind,owned):
    class Tk:
        class TclError(Exception):
            pass
    key=f"focused-filter-{kind}-1"
    payload=make()
    token=(key,1)
    calls=[]
    app=NS(_ui_worker_poll_job=None,_ui_worker_shutdown=False,_ui_close_requested=False,
           _ui_worker_queue=queue.Queue(),_ui_worker_generations={key:1 if owned else 2},
           _ui_worker_active={token},_ui_worker_close_wait=set(),
           _ui_worker_handlers={token:(calls.append,None)} if owned else {})
    app._ui_worker_queue.put(("done",key,1,payload,None,None))
    runtime.poll_ui_worker_queue(app,deps=dict(tk=Tk,queue=queue,traceback=traceback))
    assert not app._ui_worker_active
    if owned:
        assert calls==[payload]
        assert_live(payload)
    else:
        assert not calls
        assert_closed(payload)
