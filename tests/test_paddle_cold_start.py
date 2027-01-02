"""Exercise the historical headword factory without downloading Paddle weights."""
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from picture_capture import paddle_headwords_core as core
from picture_capture.layout import detection
from picture_capture.runtime import windows_gpu


@pytest.fixture
def factory(monkeypatch):
    monkeypatch.setattr(core, "_paddle_language", lambda settings: settings.lang)
    monkeypatch.setattr(core, "resolve_paddle_device", lambda: "cpu")
    monkeypatch.setattr(core, "_ENGINE_CACHE", {})
    monkeypatch.setattr(detection, "clear_text_detection_cache", lambda: None)
    monkeypatch.setattr(windows_gpu, "configure_windows_nvidia_dlls", lambda: None)
    fake = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "paddleocr", fake)
    return fake


def _engine(language="en"):
    return core.get_paddle_engine(SimpleNamespace(
        lang=language, paddle_use_textline_orientation=False, paddle_ocr_version="PP-OCRv5",
    ))


@pytest.mark.parametrize("fail", [False, True])
def test_concurrent_cold_misses_share_one_attempt_and_retry(factory, monkeypatch, fail):
    both_read = Event()
    calls = []

    class Cache(dict):
        misses = 0

        def get(self, key):
            result = super().get(key)
            if result is None:
                self.misses += 1
                if self.misses == 2:
                    both_read.set()
            return result

    monkeypatch.setattr(core, "_ENGINE_CACHE", Cache())

    def construct(**kwargs):
        calls.append(kwargs)
        assert both_read.wait(5)
        if fail:
            raise ValueError("bad configuration")
        return object()

    factory.PaddleOCR = construct
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(_engine) for _ in range(2)]
        for job in jobs:
            if fail:
                with pytest.raises(RuntimeError, match="bad configuration"):
                    job.result(timeout=10)
            else:
                assert job.result(timeout=10) is jobs[0].result()
    assert len(calls) == 1
    if fail:
        assert not core._ENGINE_CACHE
        fail = False
    assert _engine() is _engine()
    assert len(calls) == (2 if jobs[0].exception() else 1)


def test_different_cold_languages_build_in_parallel(factory):
    ready = Barrier(2, timeout=5)

    def construct(**kwargs):
        ready.wait()
        return kwargs["lang"]

    factory.PaddleOCR = construct
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(_engine, ["en", "ch"])) == ["en", "ch"]
    assert len(core._ENGINE_CACHE) == 1
