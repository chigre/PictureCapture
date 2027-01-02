"""A blocked network lookup must not own a closed Review window."""
from __future__ import annotations

import gc
import queue
import threading
import weakref
from types import SimpleNamespace

import pytest

from picture_capture.ui.review_lookup_workflow import _start_network_lookup


class _Review:
    def __init__(self):
        self._network_lookup_job = "initial"
        self._network_lookup_serial = 8
        self._network_pending_serials = set()
        self._network_poll_job = None
        self._network_result_queue = queue.Queue()
        self.page = bytearray(1024 * 1024)
        self.calls = []

    def after(self, delay, callback):
        self.calls.append(delay)
        return "poll"

    def _poll_network_lookup_results(self):
        raise AssertionError("worker must not invoke UI")


@pytest.mark.parametrize("fail", [False, True])
@pytest.mark.parametrize("serial,word,valid", [
    (8, "alpha", True), (7, "alpha", False), (8, "", False),
])
def test_lookup_worker_does_not_keep_review_alive(fail, serial, word, valid):
    entered, release = threading.Event(), threading.Event()
    threads = []

    def lookup(value):
        assert value == word
        entered.set()
        assert release.wait(5)
        if fail:
            raise RuntimeError("failure")
        return ("ok", word)

    def spawn(**kwargs):
        thread = threading.Thread(**kwargs)
        threads.append(thread)
        return thread

    review = _Review()
    output = review._network_result_queue
    owner = weakref.ref(review)
    deps = SimpleNamespace(
        lookup_word_free=lookup, threading=SimpleNamespace(Thread=spawn),
    )
    try:
        _start_network_lookup(review, deps, serial, word)
        assert review._network_lookup_job is None
        if not valid:
            assert not threads and not review.calls and not review._network_pending_serials
            return
        assert entered.wait(5)
        assert review.calls == [100] and review._network_pending_serials == {serial}
        del review
        gc.collect()
        assert owner() is None
        release.set()
        threads[0].join(5)
        assert not threads[0].is_alive()
        assert output.get_nowait() == (serial, word, None if fail else ("ok", word))
    finally:
        release.set()
        for thread in threads:
            thread.join(5)
