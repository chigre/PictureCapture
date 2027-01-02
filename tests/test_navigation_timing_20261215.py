import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
diagnose = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))["_navigation_method_diagnostic"]


def test_nested_timing_and_restoration():
    ticks = [0]
    def sync():
        ticks[0] += 30
        return "sync"
    app = SimpleNamespace(sync_quick_settings=sync)
    def load(index):
        ticks[0] += 10
        assert app.sync_quick_settings() == "sync"
        ticks[0] += index
        return index
    app.load_page = load
    seen = []
    def navigate(index):
        seen.append(app.load_page(index))
        ticks[0] += 5
    result = diagnose(app, navigate, (1, 2, 3), clock=lambda: ticks[0])
    assert seen == [1, 2, 3]
    assert result["total_elapsed_ns"] == 141
    assert result["total_delta_bytes"] is None
    assert result["methods"]["load_page"]["inclusive_elapsed_ns"] == 126
    assert result["methods"]["load_page"]["max_elapsed_ns"] == 43
    assert result["methods"]["sync_quick_settings"]["inclusive_elapsed_ns"] == 90
    assert result["methods"]["load_page"]["measured_calls"] == 0
    assert app.load_page is load and app.sync_quick_settings is sync
    def fail(index):
        navigate(index)
        raise RuntimeError("interrupted")
    with pytest.raises(RuntimeError, match="interrupted"):
        diagnose(app, fail, (1,), clock=lambda: ticks[0])
    assert app.load_page is load and app.sync_quick_settings is sync


def test_allocator_and_timing_modes_are_separate():
    app = SimpleNamespace(load_page=lambda _: None)
    with pytest.raises(ValueError, match="separate"):
        diagnose(app, app.load_page, (1,), clock=lambda: 0, probe=lambda: 0)
    count = [0]
    def load(index):
        count[0] += index
    app.load_page = load
    report = diagnose(app, lambda i: app.load_page(i), (1, 2), probe=lambda: count[0])
    assert report["total_delta_bytes"] == 3
    assert report["methods"]["load_page"]["inclusive_delta_bytes"] == 3
    assert "inclusive_elapsed_ns" not in report["methods"]["load_page"]
    assert report["total_elapsed_ns"] is None
