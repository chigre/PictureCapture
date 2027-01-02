"""Terminal delivery for main-window workers and optional network lookup."""
import gc
import queue
import threading
import traceback
import weakref
from types import SimpleNamespace

import pytest

from picture_capture.ui import background_job_runtime as runtime
from picture_capture.ui import review_lookup_workflow as lookup


class Tk:
    class TclError(Exception):
        pass


def worker_app():
    return SimpleNamespace(
        _ui_worker_shutdown=False, _ui_close_requested=False,
        _ui_worker_generations={}, _ui_worker_handlers={}, _ui_worker_active=set(),
        _ui_worker_close_wait=set(), _ui_worker_queue=queue.Queue(),
        _ui_worker_poll_job=None, after=lambda *a: "poll",
        _poll_ui_worker_queue=lambda: None,
    )


def thread_factory(threads):
    def spawn(**kwargs):
        thread = threading.Thread(**kwargs)
        threads.append(thread)
        return thread
    return SimpleNamespace(Thread=spawn)


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit, OSError])
@pytest.mark.parametrize("wait_on_close", [False, True])
def test_main_worker_interruption_delivers_terminal_error(error, wait_on_close):
    app = worker_app()
    received, threads = [], []
    original = error("synthetic error")

    def work():
        raise original

    deps = dict(threading=thread_factory(threads), traceback=traceback,
                queue=queue, tk=Tk)
    assert runtime.start_ui_worker(
        app, "example", work, lambda value: pytest.fail("unexpected success"),
        lambda exc, detail: received.append((exc, detail)),
        wait_on_close=wait_on_close, deps=deps,
    ) == 1
    threads[0].join(5)
    assert not threads[0].is_alive()
    runtime.poll_ui_worker_queue(app, deps=deps)
    assert not app._ui_worker_active
    assert not app._ui_worker_handlers
    assert not app._ui_worker_close_wait
    assert len(received) == 1
    assert error.__name__ in received[0][1]
    if error is OSError:
        assert received[0][0] is original
    else:
        assert isinstance(received[0][0], RuntimeError)


@pytest.mark.parametrize("format_error", [ValueError, KeyboardInterrupt])
def test_main_worker_traceback_failure_does_not_strand_close_wait(format_error):
    app = worker_app()
    threads, received = [], []

    def work():
        raise OSError("synthetic error")

    def broken_traceback():
        raise format_error("cannot format")

    deps = dict(threading=thread_factory(threads),
                traceback=SimpleNamespace(format_exc=broken_traceback),
                queue=queue, tk=Tk)
    runtime.start_ui_worker(app, "example", work, lambda value: None,
                            lambda exc, detail: received.append((exc, detail)),
                            wait_on_close=True, deps=deps)
    threads[0].join(5)
    assert not threads[0].is_alive()
    runtime.poll_ui_worker_queue(app, deps=deps)
    assert not app._ui_worker_active and not app._ui_worker_close_wait
    assert len(received) == 1
    assert isinstance(received[0][0], RuntimeError)
    assert received[0][1] is None


class Review:
    def __init__(self):
        self._network_lookup_job = "lookup"
        self._network_lookup_serial = 2
        self._network_lookup_word = "word"
        self._network_pending_serials = set()
        self._network_poll_job = None
        self._network_result_queue = queue.Queue()
        self._network_lookup_cache = {}
        self.applied = []

    def after(self, *args):
        return "poll"

    def _poll_network_lookup_results(self):
        pass

    def _apply_network_lookup_result(self, *args):
        self.applied.append(args)


@pytest.mark.parametrize("fault", ["poll", "constructor", "start"])
@pytest.mark.parametrize("older_pending", [False, True])
def test_lookup_launch_failure_retires_only_current_request(fault, older_pending):
    review = Review()
    if older_pending:
        review._network_pending_serials.add(1)
        if fault != "poll":
            review._network_poll_job = "older-poll"

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic launch failure")

    def unexpected(*args):
        pytest.fail("lookup must not execute")

    if fault == "poll":
        review.after = fail
        factory = SimpleNamespace(Thread=unexpected)
    elif fault == "constructor":
        factory = SimpleNamespace(Thread=fail)
    else:
        factory = SimpleNamespace(Thread=lambda **kw: SimpleNamespace(start=fail))
    deps = SimpleNamespace(lookup_word_free=unexpected, threading=factory)
    lookup._start_network_lookup(review, deps, 2, "word")
    assert review._network_pending_serials == ({1} if older_pending else set())
    assert review.applied == [(2, "word", None)]
    assert review._network_result_queue.empty()
    if older_pending and fault != "poll":
        assert review._network_poll_job == "older-poll"


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit, OSError])
def test_interrupted_lookup_delivers_failure_and_retires_pending(error):
    review = Review()
    threads = []

    def work(word):
        raise error()

    deps = SimpleNamespace(lookup_word_free=work, threading=thread_factory(threads), queue=queue)
    lookup._start_network_lookup(review, deps, 2, "word")
    threads[0].join(5)
    assert not threads[0].is_alive()
    lookup._poll_network_lookup_results(review, deps)
    assert not review._network_pending_serials
    assert review._network_poll_job is None
    assert review.applied == [(2, "word", None)]


def test_plain_worker_does_not_capture_ui_owner():
    class App:
        pass

    app = App()
    app.__dict__.update(vars(worker_app()))
    reference = weakref.ref(app)
    delivery = app._ui_worker_queue
    threads = []
    entered, release = threading.Event(), threading.Event()

    def work():
        entered.set()
        assert release.wait(5)
        return "done"

    deps = dict(threading=thread_factory(threads), traceback=traceback)
    try:
        runtime.start_ui_worker(app, "example", work, lambda value: None, deps=deps)
        assert entered.wait(5)
        del app
        gc.collect()
        assert reference() is None
    finally:
        release.set()
        for thread in threads:
            thread.join(5)
    assert delivery.get_nowait() == ("done", "example", 1, "done", None, None)


@pytest.mark.parametrize("row_height", [False, True])
@pytest.mark.parametrize("owned", [False, True])
def test_review_render_results_release_only_pixels_never_delivered_to_an_owner(row_height, owned):
    from PIL import Image

    app = worker_app()
    key = "review-render-1-height-0" if row_height else "review-render-1"
    image = Image.new("RGB", (8, 8), "white")
    result = image if row_height else ([image, image], 1.0, object())
    calls = []
    token = (key, 1)
    app._ui_worker_generations[key] = 1 if owned else 2
    app._ui_worker_active.add(token)
    if owned:
        app._ui_worker_handlers[token] = (calls.append, None)
    app._ui_worker_queue.put(("done", key, 1, result, None, None))
    try:
        runtime.poll_ui_worker_queue(app, deps=dict(queue=queue, tk=Tk, traceback=traceback))
        if owned:
            assert len(calls) == 1 and calls[0] is result
            assert image.getpixel((0, 0)) == (255, 255, 255)
        else:
            assert not calls
            with pytest.raises(ValueError, match="closed"):
                image.getpixel((0, 0))
    finally:
        image.close()
