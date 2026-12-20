"""Round 47 Paddle lifecycle: physical owner and live cache/constructor hooks."""
from __future__ import annotations

import inspect
import os
import sys
from types import ModuleType, SimpleNamespace

import pytest

from picture_capture import ocr_channel
from picture_capture.ocr import paddle_engine_lifecycle


def test_paddle_factory_has_one_real_owner_and_patchable_historical_api():
    assert "_paddle_engine_lifecycle.create_paddle_engine_impl" in inspect.getsource(
        ocr_channel._create_paddle_engine
    )
    assert "_paddle_engine_lifecycle.clear_cached_engines" in inspect.getsource(
        ocr_channel.clear_ocr_channel_paddle_engine_cache
    )
    assert "FLAGS_enable_pir_api" in inspect.getsource(
        paddle_engine_lifecycle.create_paddle_engine_impl
    )
    assert "clear_text_detection_cache()" in inspect.getsource(
        paddle_engine_lifecycle.create_paddle_engine_impl
    )
    assert tuple(inspect.signature(ocr_channel._create_paddle_engine).parameters) == ("settings",)


def test_live_cache_gpu_bootstrap_and_constructor_fallback(monkeypatch):
    from picture_capture.layout import detection
    from picture_capture.runtime import windows_gpu
    from picture_capture.quality import inference_monitor

    events = []
    class FakeEngine:
        def __init__(self, **kwargs):
            events.append(("constructor", dict(kwargs)))
            if "cpu_threads" in kwargs:
                raise TypeError("unsupported cpu_threads")
            self.kwargs = kwargs

    paddle = ModuleType("paddleocr")
    paddle.PaddleOCR = FakeEngine
    monkeypatch.setitem(sys.modules, "paddleocr", paddle)
    monkeypatch.setattr(detection, "clear_text_detection_cache", lambda: events.append("clear"))
    monkeypatch.setattr(windows_gpu, "configure_windows_nvidia_dlls", lambda: events.append("dlls"))
    monkeypatch.setattr(inference_monitor, "record_model_event", lambda *xs: events.append(("model", xs)))
    monkeypatch.setattr(ocr_channel, "_paddle_language", lambda _: "en")
    monkeypatch.setattr(ocr_channel, "resolve_inference_policy", lambda: SimpleNamespace(
        device="cpu", mkldnn=False, cpu_threads=2,
    ))
    monkeypatch.setattr(ocr_channel, "paddle_constructor_variants", lambda kw, policy: [
        dict(kw, device=policy.device, cpu_threads=2)
    ])
    monkeypatch.setenv("FLAGS_enable_pir_api", "1")
    ocr_channel.clear_ocr_channel_paddle_engine_cache()
    engine=ocr_channel._create_paddle_engine(object())
    assert engine.kwargs["device"] == "cpu"
    assert "cpu_threads" not in engine.kwargs
    assert ocr_channel._create_paddle_engine(object()) is engine
    assert os.environ["FLAGS_enable_pir_api"] == "0"
    assert events[0:2] == ["clear", "dlls"]
    assert [x for x in events if isinstance(x, tuple) and x[0]=="constructor"] == [
        ("constructor", {"lang": "en", "ocr_version": "PP-OCRv5",
          "use_doc_orientation_classify": False, "use_doc_unwarping": False,
          "use_textline_orientation": False, "device": "cpu", "cpu_threads": 2}),
        ("constructor", {"lang": "en", "ocr_version": "PP-OCRv5",
          "use_doc_orientation_classify": False, "use_doc_unwarping": False,
          "use_textline_orientation": False, "device": "cpu"})
    ]
    assert ("model", ("PaddleOCR", "cpu", False, 2)) in events
    ocr_channel.clear_ocr_channel_paddle_engine_cache()


def test_concurrent_cold_channel_requests_construct_one_engine(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Event, Lock

    from picture_capture.layout import detection
    from picture_capture.runtime import windows_gpu
    from picture_capture.quality import inference_monitor

    entered = Event()
    release = Event()
    ready = Barrier(4, timeout=5)
    calls_lock = Lock()
    constructors, model_events = [], []

    class FakeEngine:
        def __init__(self, **kwargs):
            with calls_lock:
                constructors.append(kwargs)
            entered.set()
            assert release.wait(5)

    paddle = ModuleType("paddleocr")
    paddle.PaddleOCR = FakeEngine
    monkeypatch.setitem(sys.modules, "paddleocr", paddle)
    monkeypatch.setattr(detection, "clear_text_detection_cache", lambda: None)
    monkeypatch.setattr(windows_gpu, "configure_windows_nvidia_dlls", lambda: None)
    monkeypatch.setattr(inference_monitor, "record_model_event", lambda *args: model_events.append(args))
    monkeypatch.setattr(ocr_channel, "_paddle_language", lambda _: "en")

    def policy():
        ready.wait()
        return SimpleNamespace(device="cpu", mkldnn=False, cpu_threads=2)

    monkeypatch.setattr(ocr_channel, "resolve_inference_policy", policy)
    monkeypatch.setattr(ocr_channel, "paddle_constructor_variants",
                        lambda kw, policy: [dict(kw, device=policy.device)])
    ocr_channel.clear_ocr_channel_paddle_engine_cache()
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(ocr_channel._create_paddle_engine, object()) for _ in range(4)]
            try:
                assert entered.wait(5)
                # A different thread must not enter the cache during model creation.
                acquired = ocr_channel._PADDLE_ENGINE_CACHE_LOCK.acquire(blocking=False)
                if acquired:
                    ocr_channel._PADDLE_ENGINE_CACHE_LOCK.release()
                assert not acquired
            finally:
                release.set()
            engines = [future.result(timeout=5) for future in futures]
        assert all(engine is engines[0] for engine in engines)
        assert len(constructors) == len(model_events) == 1
    finally:
        ocr_channel.clear_ocr_channel_paddle_engine_cache()


def test_failed_cold_constructor_releases_cache_lock_and_allows_retry(monkeypatch):
    from picture_capture.layout import detection
    from picture_capture.runtime import windows_gpu
    from picture_capture.quality import inference_monitor

    calls = []
    class FakeEngine:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                raise RuntimeError("fixture constructor failure")

    paddle = ModuleType("paddleocr")
    paddle.PaddleOCR = FakeEngine
    monkeypatch.setitem(sys.modules, "paddleocr", paddle)
    monkeypatch.setattr(detection, "clear_text_detection_cache", lambda: None)
    monkeypatch.setattr(windows_gpu, "configure_windows_nvidia_dlls", lambda: None)
    monkeypatch.setattr(inference_monitor, "record_model_event", lambda *args: None)
    monkeypatch.setattr(ocr_channel, "_paddle_language", lambda _: "en")
    monkeypatch.setattr(ocr_channel, "resolve_inference_policy", lambda: SimpleNamespace(
        device="cpu", mkldnn=False, cpu_threads=2))
    monkeypatch.setattr(ocr_channel, "paddle_constructor_variants",
                        lambda kw, policy: [dict(kw, device=policy.device)])
    ocr_channel.clear_ocr_channel_paddle_engine_cache()
    try:
        with pytest.raises(RuntimeError, match="fixture constructor failure"):
            ocr_channel._create_paddle_engine(object())
        engine = ocr_channel._create_paddle_engine(object())
        assert ocr_channel._create_paddle_engine(object()) is engine
        assert len(calls) == 2
    finally:
        ocr_channel.clear_ocr_channel_paddle_engine_cache()



def test_cpu_only_channel_worker_never_retries_without_thread_budget(monkeypatch):
    from picture_capture.layout import detection
    from picture_capture.runtime import windows_gpu
    from picture_capture.quality.inference_performance import InferencePolicy

    calls = []
    class FakeEngine:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            raise TypeError("cpu_threads unsupported")
    fake = ModuleType("paddleocr")
    fake.PaddleOCR = FakeEngine
    monkeypatch.setitem(sys.modules, "paddleocr", fake)
    monkeypatch.setenv("PICTURE_CAPTURE_ORDINARY_CPU_POOL_WORKER", "1")
    monkeypatch.setattr(ocr_channel, "_paddle_language", lambda _: "en")
    monkeypatch.setattr(ocr_channel, "resolve_inference_policy",
                        lambda: InferencePolicy("cpu", "off", 1, 2))
    monkeypatch.setattr(detection, "clear_text_detection_cache", lambda: None)
    monkeypatch.setattr(windows_gpu, "configure_windows_nvidia_dlls", lambda: None)
    ocr_channel.clear_ocr_channel_paddle_engine_cache()
    try:
        with pytest.raises(RuntimeError, match="初始化失败"):
            ocr_channel._create_paddle_engine(object())
        assert len(calls) == 1
        assert calls[0]["device"] == "cpu" and calls[0]["cpu_threads"] == 2
    finally:
        ocr_channel.clear_ocr_channel_paddle_engine_cache()
