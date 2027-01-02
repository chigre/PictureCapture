"""Bound retained focused crop pixels while preserving borrowed and live delivery."""
from contextlib import ExitStack
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.ui import focused_crop_cache as owner
from picture_capture.ui import focused_filter_workflow as flow


@pytest.fixture
def payload_factory():
    with ExitStack() as stack:
        def make(width, height=10, count=1):
            crops = [stack.enter_context(Image.new("RGB",(width,height),"red")) for _ in range(count)]
            return crops, 1.0, [(1,1)] * count
        yield make


def test_native_budget_evicts_oldest_and_preserves_borrowed_pixels(monkeypatch,payload_factory):
    monkeypatch.setattr(owner,"_FOCUSED_CACHE_BYTES",1200)
    cache={}
    a,b,c=(payload_factory(15) for _ in range(3))
    for key,payload in enumerate((a,b,c)):
        owner.store_focused_crop_payload(cache,key,payload)
    assert list(cache)==[1,2]
    assert sum(map(owner.focused_payload_pixel_bytes,cache.values()))==1200
    assert a[0][0].getpixel((0,0))==(255,0,0)


def test_oversized_result_is_not_retained_but_remains_available_for_paint(monkeypatch,payload_factory):
    monkeypatch.setattr(owner,"_FOCUSED_CACHE_BYTES",1000)
    app=NS(_filter_batch_render_cache={})
    small,large=payload_factory(10),payload_factory(30)
    flow._cache_filter_batch_payload(app,None,"a",small)
    flow._cache_filter_batch_payload(app,None,"b",large)
    assert app._filter_batch_render_cache=={"a":small}
    assert large[0][0].getpixel((0,0))==(255,0,0)
    flow._cache_filter_batch_payload(app,None,"a",large)
    assert not app._filter_batch_render_cache
    assert small[0][0].getpixel((0,0))==(255,0,0)


def test_replaced_key_retains_historical_insertion_order(payload_factory):
    cache={}
    payload=payload_factory(1)
    for i in range(4):
        owner.store_focused_crop_payload(cache,i,payload)
    owner.store_focused_crop_payload(cache,0,payload)
    owner.store_focused_crop_payload(cache,4,payload)
    assert list(cache)==[2,3,0,4]


@pytest.mark.parametrize("payload",[(),([object()],1.0,[]),("adapter",1.0,[]),None])
def test_alternate_payloads_keep_legacy_count_bound(payload):
    cache={}
    for i in range(9):
        owner.store_focused_crop_payload(cache,i,payload)
    assert list(cache)==[5,6,7,8]
    assert owner.focused_payload_pixel_bytes(payload)==0


def test_mixed_native_and_adapter_pixels_still_count_known_buffers(payload_factory):
    payload=payload_factory(5,count=2)
    payload[0].append(object())
    assert owner.focused_payload_pixel_bytes(payload)==400


def test_budget_remains_bounded_over_repeated_batches(monkeypatch,payload_factory):
    monkeypatch.setattr(owner,"_FOCUSED_CACHE_BYTES",4000)
    cache={}
    payloads=[payload_factory(width) for width in (10,20,30,50,100,101)]
    for i in range(500):
        owner.store_focused_crop_payload(cache,i%11,payloads[i%len(payloads)])
        assert len(cache)<=4
        assert sum(map(owner.focused_payload_pixel_bytes,cache.values()))<=4000
