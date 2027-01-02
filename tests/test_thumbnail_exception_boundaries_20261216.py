"""Thumbnail task completion, descriptor ownership and Tk publication failures."""
from collections import OrderedDict
from types import SimpleNamespace
import os
import tkinter as tk

import pytest
from PIL import Image

from picture_capture.thumbnail import cache, tasks
from picture_capture.ui import page_thumbnails as ui


@pytest.mark.parametrize("bad_format", [ValueError, KeyboardInterrupt, SystemExit])
def test_unformattable_worker_error_releases_slot(monkeypatch, tmp_path, bad_format):
    class BadError(Exception):
        def __str__(self):
            raise bad_format("broken formatter")

    def decode(*args):
        raise BadError()

    monkeypatch.setattr(tasks, "get_page_thumbnail", decode)
    pool = tasks.ThumbnailTasks(workers=1)
    try:
        assert pool.submit(0, ("bad",), tmp_path, tmp_path / "scan", {}) == 1
        pool._pool.shutdown(wait=True)
        result, = pool.collect()
        assert result.error == "BadError"
        assert pool.active == 0
    finally:
        pool.shutdown()


@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
def test_thumbnail_descriptor_closed_on_fdopen_failure(tmp_path, monkeypatch, failure):
    descriptors = []

    def deny(fd, *args, **kwargs):
        descriptors.append(fd)
        raise failure("open failed")

    monkeypatch.setattr(os, "fdopen", deny)
    path = tmp_path / "preview.png"
    path.write_bytes(b"prior")
    try:
        with Image.new("RGB", (10, 10)) as image:
            with pytest.raises(failure):
                cache._publish_cache(image, path, "sig")
        assert len(descriptors) == 1
        with pytest.raises(OSError):
            os.fstat(descriptors[0])
        assert path.read_bytes() == b"prior"
        assert not list(tmp_path.glob(".*.tmp"))
    finally:
        for fd in descriptors:
            try:
                os.close(fd)
            except OSError:
                pass


def test_cache_publication_preserves_pixels_and_metadata(tmp_path):
    path = tmp_path / "preview.png"
    with Image.new("RGB", (10, 10), "red") as image:
        cache._publish_cache(image, path, "sig")
    with Image.open(path) as saved:
        assert saved.getpixel((0, 0)) == (255, 0, 0)
        assert saved.info[cache.FINGERPRINT_KEY] == "sig"


@pytest.fixture
def view(monkeypatch):
    v = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    v._worker_pending = {0: (1, (0, (0,))), 1: (2, (0, (1,)))}
    v._worker_failures = {}
    v._warm_done = set()
    v._photos = OrderedDict()
    v._attached = {}
    v._visible_order = ["0", "1"]
    v._generation = 0
    v.width = 40
    v._visible_enabled = lambda: True
    v._view_key = lambda index: (index,)
    v._trim_photo_cache = lambda: None
    v.dispatches = []
    v._dispatch_jobs = lambda: v.dispatches.append(True)
    v.items = {}
    v.tree = SimpleNamespace(
        exists=lambda iid: True,
        item=lambda iid, **kwargs: v.items.update({iid: kwargs}),
    )
    monkeypatch.setattr(ui.ImageTk, "PhotoImage", lambda *a, **kw: "photo")
    return v


@pytest.mark.parametrize("error", [OSError, ValueError, tk.TclError])
def test_photo_failure_is_quarantined(view, monkeypatch, error):
    with Image.new("RGB", (10, 10), "red") as image:
        result = tasks.ThumbnailResult(1, 0, (0, (0,)), image)
        view._tasks = SimpleNamespace(collect=lambda: [result])

        def fail(*args, **kwargs):
            raise error("publish failed")

        monkeypatch.setattr(ui.ImageTk, "PhotoImage", fail)
        view._collect_results()
        assert view._worker_failures[0] == (0,)
        assert view.items["0"]["text"] == "×"
        assert image.getpixel((0, 0)) == (255, 0, 0)
        assert view.dispatches == [True]


def test_failed_row_does_not_lose_later_result(view):
    with Image.new("RGB", (10, 10), "red") as image:
        results = [
            tasks.ThumbnailResult(1, 0, (0, (0,)), None, "bad"),
            tasks.ThumbnailResult(2, 1, (0, (1,)), image),
        ]
        view._tasks = SimpleNamespace(collect=lambda: results)

        def item(iid, **kwargs):
            if iid == "0":
                raise tk.TclError("row gone")
            view.items[iid] = kwargs

        view.tree.item = item
        view._collect_results()
        assert not view._worker_pending
        assert view._attached["1"] == (1,)
        assert view.dispatches == [True]
