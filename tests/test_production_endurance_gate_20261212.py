"""Endurance gate must reject insufficient evidence and persistent growth."""
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
memory_report = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))["_endurance_memory_report"]
MIB = 1024**2


def test_endurance_rejects_short_session():
    with pytest.raises(RuntimeError, match="eight"):
        memory_report([300 * MIB] * 7)


def test_endurance_ignores_initial_allocator_warmup():
    data = [100, 180, 300, 305, 301, 309, 305, 302]
    report = memory_report([value * MIB for value in data])
    assert report["baseline_rss_bytes"] == 301 * MIB
    assert report["tail_rss_bytes"] == 305 * MIB


def test_endurance_fails_persistent_growth():
    data = [100, 200, 300, 300, 300, 500, 510, 520]
    with pytest.raises(RuntimeError, match="sustained RSS growth"):
        memory_report([value * MIB for value in data])


@pytest.mark.parametrize("invalid", [0, -1, None, 300.5])
def test_endurance_rejects_invalid_rss_measurement(invalid):
    data = [300 * MIB] * 8
    data[4] = invalid
    with pytest.raises(RuntimeError, match="RSS measurements"):
        memory_report(data)



def test_short_memory_diagnostic_is_separate_from_endurance_gate():
    import inspect

    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    diagnostic = inspect.getsource(smoke["_exercise_high_resolution_diagnostic"])
    endurance = inspect.getsource(smoke["_exercise_production_endurance"])
    assert "_exercise_high_resolution(" in diagnostic
    assert "_endurance_phase_sample(" in diagnostic
    assert "app._load_project(root)" in diagnostic
    assert "_endurance_memory_report(" not in diagnostic
    assert "_endurance_memory_report(" in endurance
    assert "minutes * 60" in endurance
    workflow = (ROOT / ".github/workflows/production-endurance.yml").read_text()
    assert "--endurance-minutes 120" in workflow
    assert "--high-resolution-cycles" not in workflow



def test_mixed_diagnostic_cannot_be_confused_with_formal_acceptance():
    import inspect

    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    source = inspect.getsource(smoke["_exercise_production_endurance"])
    assert '"diagnostic_only": True' in source
    assert "len(cycles) < diagnostic_cycles if diagnostic_cycles else" in source
    assert source.index("if diagnostic_cycles:") < source.index("_endurance_memory_report(")
    workflow = (ROOT / ".github/workflows/production-endurance.yml").read_text()
    assert "--endurance-minutes 120" in workflow
    assert "--mixed-diagnostic-cycles" not in workflow



def test_image_owner_hints_record_shape_and_fields_without_content():
    from PIL import Image

    summarize = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))["_large_image_owner_summary"]
    image = Image.new("RGB", (800, 600))
    owner = {"private_source": image, "word": "NEVER_INCLUDE_THIS_TEXT"}
    try:
        summary = summarize(image, [image])
        assert summary["size"] == [800, 600] and summary["mode"] == "RGB"
        assert any(hint.get("kind") == "dict" and "private_source" in hint.get("fields", ())
                   for hint in summary["owners"])
        assert "NEVER_INCLUDE_THIS_TEXT" not in repr(summary)
        assert owner["private_source"] is image
    finally:
        image.close()



def test_native_allocator_parser_uses_aggregate_totals_without_double_counting():
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    parse = smoke["_parse_native_malloc_info"]
    xml = b"""<malloc version="1">
      <heap nr="0"><total type="rest" size="100"/><system type="current" size="1000"/></heap>
      <heap nr="1"><total type="rest" size="200"/><system type="current" size="2000"/></heap>
      <total type="fast" size="50"/><total type="rest" size="300"/>
      <total type="mmap" size="4000"/><system type="current" size="3000"/>
    </malloc>"""
    assert parse(xml) == {
        "native_malloc_arena_count": 2,
        "native_malloc_arena_bytes": 3000,
        "native_malloc_free_bytes": 350,
        "native_malloc_mmap_bytes": 4000,
        "native_malloc_nonfree_estimate_bytes": 6650,
    }


def test_native_allocator_probe_is_optional_and_nonnegative():
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    for _ in range(3):
        result = smoke["_native_malloc_snapshot"]()
        if result:
            assert result["native_malloc_arena_count"] >= 1
            assert all(type(value) is int and value >= 0 for value in result.values())
