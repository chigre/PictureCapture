"""Disabled thumbnail views drain retired workers without restarting decode."""
from collections import OrderedDict
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.thumbnail.tasks import ThumbnailResult
from picture_capture.ui import page_thumbnails as ui


class Tasks:
    def __init__(self):
        self.active = 2
        self.results = []
        self.cancelled = 0
        self.closed = False

    def cancel_pending(self):
        self.cancelled += 1

    def collect(self):
        items, self.results = self.results, []
        self.active -= len(items)
        return items

    def shutdown(self):
        self.closed = True
        for result in self.results:
            result.image.close()
        self.active = 0


def controller():
    v = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    v._tasks = Tasks()
    v._generation = 0
    v._worker_pending = {0: (1, (0, ("old",))), 1: (2, (0, ("old2",)))}
    v._worker_failures = {}
    v._attached = {}
    v._photos = OrderedDict()
    v._visible_order = ["0", "1"]
    v._refresh_job = "refresh"
    v._poll_job = "poll"
    v._cache_names = {}
    v._visible_enabled = lambda: False
    v._dispatch_jobs = lambda: pytest.fail("disabled view dispatched new decode")
    v.timers = []
    v.cancelled = []
    def after(delay, callback):
        v.timers.append((delay, callback))
        return str(len(v.timers))
    v.app = NS(after=after, after_cancel=v.cancelled.append)
    return v


def test_disabled_view_drains_two_retired_results_across_empty_polls():
    v = controller()
    v._clear_images()
    assert v._generation == 1 and not v._worker_pending
    assert v.cancelled == ["refresh", "poll"]
    assert [delay for delay, _ in v.timers] == [50]
    v.timers[-1][1]()
    assert len(v.timers) == 2  # workers have not finished
    images = [Image.new("RGB", (12, 16), "red") for _ in range(2)]
    try:
        for i, image in enumerate(images):
            v._tasks.results = [ThumbnailResult(i+1, i, (0, ("old",)), image, owns_image=True)]
            v.timers[-1][1]()
            with pytest.raises(ValueError, match="closed"):
                image.getpixel((0, 0))
        assert v._tasks.active == 0 and v._poll_job is None
        assert [delay for delay, _ in v.timers] == [50, 50, 50]
    finally:
        for image in images:
            image.close()


def test_destroy_cancels_timers_and_delegates_cleanup_without_scheduling():
    v = controller()
    v.close()
    assert v._tasks.closed and v._tasks.active == 0
    assert not v.timers
    assert v.cancelled == ["refresh", "poll"]
    assert v._poll_job is None and v._refresh_job is None


def test_no_retired_work_needs_no_timer():
    v = controller()
    v._tasks.active = 0
    v._clear_images()
    assert not v.timers
    assert v._poll_job is None
