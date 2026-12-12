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
