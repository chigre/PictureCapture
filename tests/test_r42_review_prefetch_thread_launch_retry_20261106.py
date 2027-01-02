"""Synthetic R4.2 prefetch thread-launch failure/retry ownership regression.

No real scans, OCR or user project files are used.
A start() exception is a possible runtime resource failure; optional
prefetch must not disrupt the ReviewWindow or pin an index as in-flight.
"""
from __future__ import annotations

import threading

import pytest

from pathlib import Path
from threading import Lock, Thread, get_ident
from types import SimpleNamespace

from picture_capture.ui import review_page_lifecycle as lifecycle


def _review(*, current_index=0, page_count=2):
    root = Path("/synthetic/prefetch-launch-retry")
    project = SimpleNamespace(
        root=root,
        images=[root / f"page-{i:02d}.png" for i in range(page_count)],
    )
    parent = SimpleNamespace(
        project=project,
        current_index=current_index,
        image=object(),
        settings=SimpleNamespace(tag="synthetic"),
        view_scale=1.0,
        canvas=SimpleNamespace(winfo_width=lambda: 800),
    )
    return SimpleNamespace(
        parent=parent,
        review_zoom=1.0,
        _prefetch_lock=Lock(),
        _prefetched_pages={},
        _prefetch_inflight=set(),
        _prefetch_closed=False,
        _review_prefetch_key=lambda: ("synthetic", 1.0, 1.0, 800),
        _page_prefetch_signature=lambda page: ("synthetic-signature", page.name),
    )


def _deps(factory):
    # Only launcher-bound dependencies are used: do not actually run a worker.
    unused = lambda *args, **kwargs: None
    return SimpleNamespace(
        replace=lambda settings: settings,
        Image=SimpleNamespace(),
        json=SimpleNamespace(),
        threading=SimpleNamespace(Thread=factory),
        Path=Path,
        ocr_cache_root=unused,
        ppp_read_path_for_image=lambda page: page.with_suffix(".ppp"),
        pdic_path=unused,
        read_pdic=unused,
        normalize_page_rgb=unused,
        effective_page_settings=unused,
        page_template_analysis_image=unused,
        derive_geometry=unused,
        read_page_sections=unused,
        sort_entries_reading_order=unused,
        read_ppp=unused,
        _review_crop_context=unused,
        _review_line_box=unused,
    )


def _thread_factory(events, *, fail_first=False):
    def make(*, target, name, daemon):
        assert callable(target)
        assert daemon is True
        class DeferredThread:
            def start(self):
                events.append(name)
                if fail_first and len(events) == 1:
                    raise RuntimeError("synthetic thread capacity exhausted")
                # A successful launch reserves the owner until the worker finishes.
        return DeferredThread()
    return make


def test_failed_prefetch_start_does_not_pin_index_and_next_attempt_retries():
    view = _review()
    launches = []
    deps = _deps(_thread_factory(launches, fail_first=True))

    # The first optional background start must be a safe no-op, not a Tk error.
    lifecycle._schedule_adjacent_preload(view, deps)
    assert launches == ["ReviewPrefetch-page-01"]
    assert view._prefetch_inflight == set()
    assert view._prefetched_pages == {}

    # A later ordinary scheduling request may legitimately retry this index.
    deps.threading = SimpleNamespace(Thread=_thread_factory(launches))
    lifecycle._schedule_adjacent_preload(view, deps)
    assert launches == ["ReviewPrefetch-page-01", "ReviewPrefetch-page-01"]
    assert view._prefetch_inflight == {1}


def test_failed_first_neighbor_does_not_block_independent_next_neighbor():
    view = _review(current_index=1, page_count=3)
    launches = []
    lifecycle._schedule_adjacent_preload(
        view, _deps(_thread_factory(launches, fail_first=True)),
    )
    assert launches == ["ReviewPrefetch-page-00", "ReviewPrefetch-page-02"]
    assert view._prefetch_inflight == {2}
    assert view._prefetched_pages == {}


def test_successful_prefetch_launch_keeps_single_flight_guard(monkeypatch):
    view = _review()
    launches, callbacks, reads = [], [], []
    caller = get_ident()
    page = view.parent.project.images[1]
    signature = ("synthetic-signature", page.name)
    stamp = ("synthetic-source-version",)
    monkeypatch.setattr(lifecycle, "page_load_source_stamp", lambda *a, **kw: stamp)
    cached = dict(project_root=str(view.parent.project.root), signature=signature,
                  page_load_source_stamp=stamp, review_key=view._review_prefetch_key())
    view._prefetched_pages[1] = cached

    def defer(*, target, name, daemon):
        launches.append(name)
        callbacks.append(target)
        return SimpleNamespace(start=lambda: None)

    def signature_for(root, image):
        reads.append((get_ident(), root, image))
        return signature

    # Scheduling must not hash either an uncached or already-inflight page.
    view._page_prefetch_signature = lambda image: reads.append((caller, image))
    view._page_prefetch_signature_for = signature_for
    deps = _deps(defer)
    deps.ppp_read_path_for_image = lambda image: reads.append(("unexpected PPP", image))
    lifecycle._schedule_adjacent_preload(view, deps)
    lifecycle._schedule_adjacent_preload(view, deps)
    assert launches == ["ReviewPrefetch-page-01"]
    assert view._prefetch_inflight == {1}
    assert reads == []

    worker = Thread(target=callbacks[0])
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert len(reads) == 1 and reads[0][0] != caller
    assert reads[0][1:] == (view.parent.project.root, page)
    assert view._prefetch_inflight == set()
    assert view._prefetched_pages[1] is cached


def test_rapid_navigation_bounds_prefetch_jobs_and_releases_closed_window():
    view = _review(current_index=1, page_count=24)
    callbacks, reads = [], []

    def defer(*, target, name, daemon):
        callbacks.append(target)
        return SimpleNamespace(start=lambda: None)

    def failed_read(root, image):
        reads.append((root, image))
        raise OSError("synthetic unavailable optional source")

    view._page_prefetch_signature_for = failed_read
    deps = _deps(defer)
    for index in range(1, 23):
        view.parent.current_index = index
        lifecycle._schedule_adjacent_preload(view, deps)
        assert len(view._prefetch_inflight) <= 2
    assert len(callbacks) == 2
    # Real completion frees capacity; the next render can warm new neighbors.
    callbacks.pop(0)()
    assert reads == []  # obsolete jobs now stop before reading sources
    lifecycle._schedule_adjacent_preload(view, deps)
    assert len(view._prefetch_inflight) == 2
    assert len(callbacks) == 2
    # The newly scheduled neighbor remains eligible and still attempts I/O.
    callbacks.pop()()
    assert len(reads) == 1
    lifecycle._schedule_adjacent_preload(view, deps)
    assert len(view._prefetch_inflight) == 2
    assert len(callbacks) == 2
    view._prefetch_closed = True
    for callback in callbacks:
        callback()
    assert len(reads) == 1  # closed tasks never hash their sources
    assert not view._prefetch_inflight
    assert not view._prefetched_pages


def test_prefetch_anchor_is_published_on_tk_thread_before_worker_launch():
    view = _review(current_index=1, page_count=5)
    observed = []
    def launch(*, target, name, daemon):
        observed.append(view._prefetch_anchor)
        return SimpleNamespace(start=lambda: None)
    deps = _deps(launch)
    lifecycle._schedule_adjacent_preload(view, deps)
    assert observed == [(view.parent.project, 1)] * 2
    view.parent.current_index = 3
    lifecycle._schedule_adjacent_preload(view, deps)
    assert view._prefetch_anchor == (view.parent.project, 3)
    assert len(observed) == 2  # saturated workers, but anchor still updated


def _view(project, *, closed=False):
    return SimpleNamespace(_prefetch_lock=threading.Lock(),
                           _prefetch_inflight={1, 2}, _prefetch_anchor=(project, 0),
                           _prefetch_closed=closed, _prefetched_pages={})


def test_prefetch_reservation_covers_private_pixel_cleanup(monkeypatch):
    project = object()
    view = _view(project)
    entered = threading.Event()
    release = threading.Event()
    errors = []
    pixels = {"image": object()}

    def close(payload):
        assert payload is pixels
        entered.set()
        if not release.wait(5):
            raise RuntimeError("cleanup timed out")

    monkeypatch.setattr(lifecycle, "_release_prefetch_pixels", close, raising=False)

    def run():
        try:
            lifecycle._complete_prefetch_worker(view, project, 1, None, pixels)
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    try:
        assert entered.wait(2)
        with view._prefetch_lock:
            assert view._prefetch_inflight == {1, 2}
            assert len(view._prefetch_inflight) >= 2
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    assert not errors
    assert view._prefetch_inflight == {2}


@pytest.mark.parametrize("accepted", [True, False])
def test_prefetch_completion_respects_pixel_ownership(monkeypatch, accepted):
    project = object()
    view = _view(project)
    payload = {"image": object()}
    releases = []

    def store(cache, index, value, anchor):
        assert (index, anchor) == (1, 0)
        assert value is payload
        if accepted:
            cache[index] = value
        return accepted

    monkeypatch.setattr(lifecycle, "_store_prefetched_page", store, raising=False)
    monkeypatch.setattr(lifecycle, "_release_prefetch_pixels", releases.append, raising=False)
    lifecycle._complete_prefetch_worker(view, project, 1, payload, payload)
    assert view._prefetch_inflight == {2}
    assert view._prefetched_pages == ({1: payload} if accepted else {})
    assert releases == ([] if accepted else [payload])


def test_prefetch_cleanup_error_does_not_pin_reservation(monkeypatch):
    project = object()
    view = _view(project, closed=True)

    def fail(_payload):
        raise RuntimeError("close failed")

    monkeypatch.setattr(lifecycle, "_release_prefetch_pixels", fail, raising=False)
    with pytest.raises(RuntimeError, match="close failed"):
        lifecycle._complete_prefetch_worker(view, project, 1, None, {})
    assert view._prefetch_inflight == {2}

@pytest.mark.parametrize("phase", ["before", "signature", "geometry", "first_row"])
@pytest.mark.parametrize("move", ["far", "project", "adjacent"])
def test_prefetch_stops_obsolete_targets_at_phase_boundaries(tmp_path, monkeypatch, phase, move):
    from PIL import Image

    view = _review(page_count=5)
    project = view.parent.project
    project.root = tmp_path
    project.images = [tmp_path / f"page-{i:02d}.png" for i in range(5)]
    page = project.images[1]
    with Image.new("RGB", (40, 40), "white") as fixture:
        fixture.save(page)
    callbacks, events, owned = [], [], []

    def change_at(name):
        events.append(name)
        if name == phase:
            if move == "far":
                anchor = (project, 4)
            elif move == "project":
                anchor = (SimpleNamespace(root=tmp_path), 0)
            else:
                anchor = (project, 2)
            with view._prefetch_lock:
                view._prefetch_anchor = anchor

    def defer(*, target, **kwargs):
        callbacks.append(target)
        return SimpleNamespace(start=lambda: None)

    def signature(*args):
        change_at("signature")
        return ("version",)

    observe = lifecycle.page_load_source_stamp

    def stamp(*args, **kwargs):
        change_at("stamp")
        # Preserve the real file identity consumed by the bound decoder;
        # the test still independently controls every cancellation boundary.
        return observe(*args, **kwargs)

    def normalize(opened):
        image = opened.convert("RGB")
        owned.append(image)
        change_at("normalize")
        return image

    def template(image, *args):
        copy = image.copy()
        owned.append(copy)
        return copy

    def derive(*args):
        change_at("geometry")
        return object()

    def box(entry, *args):
        change_at("first_row" if entry == 0 else "second_row")
        return (0, entry * 10, 20, entry * 10 + 10)

    view._page_prefetch_signature_for = signature
    deps = _deps(defer)
    deps.Image = Image
    deps.ocr_cache_root = lambda root: root
    deps.pdic_path = lambda image: image.with_suffix(".pdic")
    deps.read_pdic = lambda path: [0, 1]
    deps.normalize_page_rgb = normalize
    deps.effective_page_settings = lambda *args: None
    deps.page_template_analysis_image = template
    deps.derive_geometry = derive
    deps.read_page_sections = lambda path: []
    deps.sort_entries_reading_order = lambda entries, *args: entries
    deps.read_ppp = lambda path: []
    deps._review_crop_context = lambda *args: (None, None)
    deps._review_line_box = box
    monkeypatch.setattr(lifecycle, "page_load_source_stamp", stamp)
    monkeypatch.setattr(lifecycle, "read_optional_page_ocr", lambda *args, **kwargs: {})

    lifecycle._schedule_adjacent_preload(view, deps)
    assert len(callbacks) == 1 and view._prefetch_inflight == {1}
    if phase == "before":
        change_at("before")
    try:
        callbacks[0]()
        assert not view._prefetch_inflight
        if move == "adjacent":
            assert set(view._prefetched_pages) == {1}
            payload = view._prefetched_pages[1]
            assert len(payload["review_crops"]) == 2
            assert all(crop.getpixel((0, 0)) == (255, 255, 255)
                       for crop in payload["review_crops"])
            assert "second_row" in events
        else:
            assert not view._prefetched_pages
            assert events[-1] == phase
            for image in owned:
                with pytest.raises(ValueError):
                    image.getpixel((0, 0))
    finally:
        for payload in view._prefetched_pages.values():
            lifecycle._release_prefetch_pixels(payload)
        for image in owned:
            image.close()
