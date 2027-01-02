"""Private native thumbnail pixels have a bounded consumer lifetime."""
from collections import OrderedDict
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.thumbnail import tasks
from picture_capture.ui import page_thumbnails as ui


@pytest.mark.parametrize("scenario", ["visible", "offscreen", "stale_ticket",
                                      "stale_generation", "source_changed",
                                      "disabled", "failed", "upload_error"])
@pytest.mark.parametrize("owned", [False, True])
def test_collected_image_release_respects_ownership(monkeypatch, scenario, owned):
    image = Image.new("RGB", (20, 30), "red")
    token = (0, ("source",))
    result = tasks.ThumbnailResult(1, 0, token, image,
                                  error="failed" if scenario == "failed" else None,
                                  owns_image=owned)
    v = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    v._worker_pending = {0: (2 if scenario == "stale_ticket" else 1, token)}
    v._worker_failures = {}
    v._warm_done = set()
    v._photos = OrderedDict()
    v._attached = {}
    v._visible_order = [] if scenario == "offscreen" else ["0"]
    v._generation = 1 if scenario == "stale_generation" else 0
    v.width = 40
    v._visible_enabled = lambda: scenario != "disabled"
    v._view_key = lambda _: ("changed",) if scenario == "source_changed" else token[1]
    v._dispatch_jobs = lambda: None
    v._tasks = NS(collect=lambda: [result])
    v.tree = NS(exists=lambda _: True, item=lambda *a, **kw: None)
    def photo(pixels, **kw):
        assert pixels.getpixel((0, 0)) == (255, 0, 0)
        if scenario == "upload_error":
            raise ValueError("injected upload failure")
        return "photo"
    monkeypatch.setattr(ui.ImageTk, "PhotoImage", photo)
    try:
        v._collect_results()
        assert bool(v._attached) == (scenario == "visible")
        if owned:
            with pytest.raises(ValueError, match="closed"):
                image.getpixel((0, 0))
        else:
            assert image.getpixel((0, 0)) == (255, 0, 0)
        if scenario == "stale_ticket":
            assert v._worker_pending == {0: (2, token)}
        else:
            assert not v._worker_pending
    finally:
        image.close()


def test_native_decoder_marks_collected_result_private(tmp_path):
    source = tmp_path / "scan.png"
    with Image.new("RGB", (24, 32), "red") as image:
        image.save(source)
    pool = tasks.ThumbnailTasks(workers=1)
    try:
        assert pool.submit(0, ("source",), tmp_path, source, {}) == 1
        pool._pool.shutdown(wait=True)
        result, = pool.collect()
        assert result.error is None and result.owns_image
        assert result.image.getpixel((0, 0)) == (255, 0, 0)
        tasks.release_collected_thumbnail(result)
        with pytest.raises(ValueError, match="closed"):
            result.image.getpixel((0, 0))
    finally:
        pool.shutdown()


def test_rejected_widget_upload_does_not_publish_photo_cache(monkeypatch):
    import tkinter as tk

    image = Image.new("RGB", (32, 48), "red")
    token = (0, ("source",))
    result = tasks.ThumbnailResult(1, 0, token, image, owns_image=True)
    view = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    view._worker_pending = {0: (1, token)}
    view._worker_failures = {}
    view._warm_done = set()
    view._photos = OrderedDict()
    view._attached = {}
    view._visible_order = ["0"]
    view._generation = 0
    view.width = 40
    view._visible_enabled = lambda: True
    view._view_key = lambda _: token[1]
    view._dispatch_jobs = lambda: None
    view._tasks = NS(collect=lambda: [result])

    def publish(iid, **kw):
        if kw.get("image"):
            raise tk.TclError("publication rejected")

    view.tree = NS(exists=lambda _: True, item=publish)
    monkeypatch.setattr(ui.ImageTk, "PhotoImage", lambda *a, **kw: "photo")
    try:
        view._collect_results()
        assert view._worker_failures == {0: token[1]}
        assert not view._photos and not view._attached
        with pytest.raises(ValueError, match="closed"):
            image.getpixel((0, 0))
    finally:
        image.close()
