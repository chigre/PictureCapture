"""Training geometry and diagnostic Layout reuse must preserve exact witnesses."""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from picture_capture.models import AppSettings
from picture_capture.training.page_geometry import (
    capture_geometry_key, capture_page_geometry, get_page_geometry,
    remember_page_geometry,
)
from picture_capture.layout import core_understanding as core


@pytest.mark.parametrize("change", ["none", "bytes", "settings", "index", "dependency"])
def test_geometry_scope_is_one_use_and_requires_same_input(tmp_path, change):
    path = tmp_path / "archived.png"
    path.write_bytes(b"sample")
    settings = AppSettings()
    deps = (object(),)
    geometry = object()
    assert capture_geometry_key(path, settings, 7, deps) is None
    with capture_page_geometry() as slot:
        key = capture_geometry_key(path, settings, 7, deps)
        remember_page_geometry(key, path, settings, 7, deps, settings, geometry, 100)
    assert capture_geometry_key(path, settings, 7, deps) is None
    index = 7
    if change == "bytes":
        path.write_bytes(b"changed sample")
    elif change == "settings":
        settings.character_height += 1
    elif change == "index":
        index += 1
    elif change == "dependency":
        deps = (object(),)
    result = get_page_geometry(slot, path, settings, index, deps)
    assert result == (settings, geometry, 100) if change == "none" else result is None
    assert get_page_geometry(slot, path, settings, index, deps) is None


@pytest.mark.parametrize("change", ["none", "pixels", "settings", "index"])
def test_traced_layout_reuse_is_exact_and_does_not_publish(monkeypatch, change):
    core.clear_layout_understanding_cache()
    settings = AppSettings()
    sentinel = SimpleNamespace(layout=object())
    class Fallback(Exception):
        pass
    def miss(*_a, **_kw):
        raise Fallback()
    monkeypatch.setattr(core, "infer_dictionary_page_layout", miss)
    monkeypatch.setattr(core, "_publish_captured_result",
                        lambda *_: pytest.fail("diagnostic must not publish"))
    with Image.new("RGB", (100, 140), "white") as image, image.copy() as second:
        with core.reuse_traced_layout(image, settings, 7, sentinel):
            index = 7
            if change == "pixels":
                second.putpixel((0, 0), (0, 0, 0))
            elif change == "settings":
                settings.character_height += 1
            elif change == "index":
                index += 1
            if change == "none":
                assert core.understand_layout_core(second, settings, page_index=index) is sentinel
            else:
                with pytest.raises(Fallback):
                    core.understand_layout_core(second, settings, page_index=index)
            assert not core._LAYOUT_CACHE
        with pytest.raises(Fallback):
            core.understand_layout_core(second, settings, page_index=index)
    assert core._DIAGNOSTIC_REUSE.get() is None


def test_unified_diagnostic_reuse_matches_independent_pipeline(monkeypatch):
    from picture_capture.ordinary import large_head_visual_diagnostics as diagnostics

    settings = AppSettings(detection_method="left_edge", columns=1,
                           character_height=20, row_padding=5,
                           manual_x=20, column_width=300, start_y=10,
                           ordinary_auto_layout=False, layout_mask_illustrations=False)
    with Image.new("RGB", (360, 480), "white") as image:
        draw = ImageDraw.Draw(image)
        for y in range(30, 420, 35):
            draw.rectangle((25, y, 40, y+18), fill="black")
            for x in range(70, 280, 24):
                draw.rectangle((x, y, x+12, y+15), fill="black")
        core.clear_layout_understanding_cache()
        baseline_reuse = diagnostics.reuse_traced_layout
        monkeypatch.setattr(diagnostics, "reuse_traced_layout", lambda *_: nullcontext())
        before = diagnostics.build_large_head_diagnostics(image, settings)
        core.clear_layout_understanding_cache()
        monkeypatch.setattr(diagnostics, "reuse_traced_layout", baseline_reuse)
        after = diagnostics.build_large_head_diagnostics(image, settings)
    assert before["enabled"] and after["enabled"]
    assert before == after
    core.clear_layout_understanding_cache()
