"""Closed Review must release its old project anchor and reject late pixels."""
from types import SimpleNamespace
import threading
import weakref

import pytest
from PIL import Image

from picture_capture.ui import review_page_lifecycle as owner
from picture_capture.ui import review_trace_lifecycle


class Project:
    pass


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("inflight", [False, True])
@pytest.mark.parametrize("anchor", [False, True])
def test_closed_review_drops_old_project_anchor(monkeypatch, cached, inflight, anchor):
    project = Project()
    reference = weakref.ref(project)
    pixel = Image.new("RGB", (8, 9))
    late = Image.new("RGB", (9, 10))
    events = []
    parent = SimpleNamespace(
        _invalidate_ui_worker=lambda key: events.append(key),
        clear_review_entry_highlight=lambda: events.append("clear"),
        redraw=lambda: events.append("redraw"),
    )
    reference_cancel = threading.Event()
    render_cancel = threading.Event()
    view = SimpleNamespace(
        _review_render_cancel=render_cancel,
        _reference_index_cancel=reference_cancel, _reference_index_pending=True,
        _reference_pending_words=[object()],
        parent=parent, _prefetch_closed=False, _prefetch_lock=threading.Lock(),
        _prefetched_pages={1: {"image": pixel}} if cached else {},
        _prefetch_inflight={2} if inflight else set(),
        _review_render_worker_key="review-render-test",
        _filter_batch_render_cache={}, _filter_prefetch_key=None,
        _filter_save_job=None, _review_auto_zoom_job=None,
        _network_lookup_serial=1, _network_lookup_job=None,
        _network_poll_job=None, _network_pending_serials=set(),
        destroy=lambda: events.append("destroy"),
    )
    parent.review_window = view
    if anchor:
        view._prefetch_anchor = (project, 1)
    monkeypatch.setattr(review_trace_lifecycle, "cancel_review_after_callbacks", lambda _: None)
    monkeypatch.setattr(review_trace_lifecycle, "dispose_closed_review_resources", lambda _: None)
    try:
        owner._finish_close_review(view, SimpleNamespace(tk=SimpleNamespace(TclError=RuntimeError)))
        assert parent.review_window is None and view._prefetch_closed
        assert reference_cancel.is_set() and render_cancel.is_set() and not view._reference_index_pending
        assert view._reference_pending_words is None
        assert view._prefetch_anchor == (None, -1)
        assert not view._prefetched_pages
        assert view._prefetch_inflight == ({2} if inflight else set())
        assert events[-3:] == ["clear", "destroy", "redraw"]
        if cached:
            with pytest.raises(ValueError):
                pixel.getpixel((0, 0))
        if inflight:
            payload = {"image": late}
            owner._complete_prefetch_worker(view, project, 2, payload, payload)
            assert not view._prefetch_inflight
            assert not view._prefetched_pages
            with pytest.raises(ValueError):
                late.getpixel((0, 0))
        del project
        assert reference() is None
    finally:
        pixel.close()
        late.close()


def test_native_destroy_retires_only_the_review_toplevel_and_preserves_worker_slots():

    registered = {}
    source = Image.new("RGB", (10, 10))
    reference_cancel = threading.Event()
    render_cancel = threading.Event()
    view = SimpleNamespace(
        _review_render_cancel=render_cancel,
        _reference_index_cancel=reference_cancel, _reference_index_pending=True,
        _reference_pending_words=[object()],
        _prefetch_lock=threading.Lock(), _prefetch_closed=False,
        _prefetch_anchor=(object(), 0), _prefetch_inflight={1},
        _prefetched_pages={1: {"image": source}},
        bind=lambda sequence, callback, **_: registered.update({sequence: callback}),
    )
    owner.bind_review_prefetch_retirement(view)
    destroy = registered["<Destroy>"]
    destroy(SimpleNamespace(widget=object()))
    assert not view._prefetch_closed and source.getpixel((0, 0)) == (0, 0, 0)
    assert not reference_cancel.is_set() and not render_cancel.is_set()
    destroy(SimpleNamespace(widget=view))
    assert reference_cancel.is_set() and render_cancel.is_set() and view._reference_pending_words is None
    assert view._prefetch_closed and view._prefetch_anchor == (None, -1)
    assert not view._prefetched_pages
    assert view._prefetch_inflight == {1}
    destroy(SimpleNamespace(widget=view))
    with pytest.raises(ValueError, match="closed"):
        source.getpixel((0, 0))
