"""Optional runtime imports must not be forced by ordinary application imports."""
import io
import subprocess
import sys
from types import SimpleNamespace

import pytest


def test_optional_ocr_and_http_bindings_are_lazy_in_a_fresh_process():
    code = """
import sys
from picture_capture.ocr import engines
from picture_capture.lexicon import network_lookup
assert 'asyncio' not in vars(engines)
assert 'Request' not in vars(network_lookup)
assert 'urlopen' not in vars(network_lookup)
assert 'asyncio' not in sys.modules, 'ordinary OCR import loaded asyncio'
import asyncio
from urllib.request import Request, urlopen
assert engines.asyncio is asyncio
assert network_lookup.Request is Request
assert network_lookup.urlopen is urlopen
assert engines._asyncio_runtime() is asyncio
assert network_lookup._http_dependency('Request') is Request
assert network_lookup._http_dependency('urlopen') is urlopen
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)


def test_lens_runtime_keeps_live_injected_asyncio_provider(monkeypatch):
    from picture_capture.ocr import engines
    injected = SimpleNamespace(run=lambda coro: coro)
    monkeypatch.setattr(engines, "asyncio", injected)
    assert engines._asyncio_runtime() is injected
    with pytest.raises(AttributeError):
        getattr(engines, "unknown_dependency")


def test_network_json_preserves_request_and_urlopen_hooks(monkeypatch):
    from picture_capture.lexicon import network_lookup as owner

    observed = []
    def request(url, *, headers):
        observed.append((url, headers))
        return "request"
    def open_url(value, *, timeout):
        observed.append((value, timeout))
        return io.BytesIO(b'{"title":"test"}')
    monkeypatch.setattr(owner, "Request", request)
    monkeypatch.setattr(owner, "urlopen", open_url)
    assert owner._read_json("https://example.invalid", 0.1) == {"title": "test"}
    assert observed == [
        ("https://example.invalid", {"User-Agent": owner.USER_AGENT, "Accept": "application/json"}),
        ("request", 1.0),
    ]
    with pytest.raises(AttributeError):
        getattr(owner, "unknown_dependency")


def test_network_json_size_limit_remains_enforced(monkeypatch):
    from picture_capture.lexicon import network_lookup as owner
    monkeypatch.setattr(owner, "MAX_JSON_RESPONSE_BYTES", 4)
    monkeypatch.setattr(owner, "Request", lambda *a, **k: object())
    monkeypatch.setattr(owner, "urlopen", lambda *a, **k: io.BytesIO(b"12345"))
    with pytest.raises(ValueError, match="exceeds"):
        owner._read_json("https://example.invalid", 2)



def test_ordinary_app_bootstrap_does_not_import_preprocessing_geometry_pipeline():
    code = """
import sys
from types import SimpleNamespace
from picture_capture.bootstrap.application import build_application
app = build_application()
assert 'picture_capture.preprocess.pipeline' not in sys.modules
assert 'picture_capture.preprocess.orthogonal_dewarp' not in sys.modules
assert not app.PictureCaptureApp._preprocess_mode_active(SimpleNamespace())
assert 'picture_capture.preprocess.pipeline' not in sys.modules
# The exact original objects (including direct compatibility imports) are
# resolved on demand. Unknown attributes must not trigger an optional import.
assert not hasattr(app, 'unknown_application_dependency')
assert 'picture_capture.preprocess.pipeline' not in sys.modules
from picture_capture.app import analyze_preprocess_path
from picture_capture.preprocess import pipeline
assert analyze_preprocess_path is pipeline.analyze_preprocess_path
deps = app._preprocess_ui_deps()
assert deps.analyze_preprocess_path is pipeline.analyze_preprocess_path
assert deps.geometry_corrected_image is pipeline.geometry_corrected_image
assert deps.PreprocessAnalysis is pipeline.PreprocessAnalysis
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)
