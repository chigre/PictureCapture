"""Task-page partition and edited display input regressions."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.ui.settings import schema
from picture_capture.ui.settings.task_parameter_groups import (
    NORMAL_SECTIONS, OCR_SECTIONS, DISPLAY_SECTIONS, partition_sections,
    validate_display_edits, review_zoom_steps, ordinary_dependency_notes,
    ocr_dependency_notes,
)


@pytest.mark.parametrize("fields,checks,sections,count", [
    (schema.NORMAL_ADVANCED_FIELDS, (), NORMAL_SECTIONS, 3),
    (schema.OCR_ADVANCED_FIELDS, schema.OCR_ADVANCED_CHECKS, OCR_SECTIONS, 5),
    (schema.DISPLAY_FIELDS, schema.DISPLAY_STYLE_CHECKS + schema.DISPLAY_CHECKS,
     DISPLAY_SECTIONS, 4),
])
def test_task_groups_preserve_all_controls(fields, checks, sections, count):
    result = partition_sections(fields, checks, sections)
    assert len(result) == count
    assert Counter(n for _, names, _ in result for n in names) == Counter(fields)
    assert Counter(c for _, _, items in result for c in items) == Counter(checks)
    extended = partition_sections((*fields, "extension"),
                                  (*checks, ("Extra", "extension_flag")), sections)
    assert extended[-1][1:] == (("extension",), (("Extra", "extension_flag"),))


@pytest.mark.parametrize("name,value", [
    ("review_zoom_percent", 1), ("review_zoom_percent", 19.5),
    ("review_zoom_percent", 251), ("review_zoom_percent", -1),
    ("review_zoom_percent", "nan"), ("review_zoom_percent", "inf"),
    ("main_entry_font_size", 4), ("main_entry_width_chars", 3),
    ("main_entry_x_ratio", 1.26), ("review_entry_font_size", 5),
    ("review_entry_vertical_padding", 31), ("review_entry_vertical_padding", 2.5),
    ("review_single_cjk_line_height", 501),
])
def test_invalid_explicit_display_edit_rejected(name, value):
    with pytest.raises(ValueError):
        validate_display_edits({name: SimpleNamespace(get=lambda: value)})


@pytest.mark.parametrize("value", [0, 20, 20.5, 250])
def test_valid_zoom_and_spin_steps(value):
    validate_display_edits({"review_zoom_percent": SimpleNamespace(get=lambda: value)})
    steps = review_zoom_steps()
    assert steps[:3] == ("0", "20", "20.5") and steps[-1] == "250"
    assert all(float(s) == 0 or 20 <= float(s) <= 250 for s in steps)


def test_scope_notes_match_configured_branches():
    assert "环境变量可覆盖" in ordinary_dependency_notes(follow=False, scale=False, scale_count=7)
    assert "允许 3 项" in ordinary_dependency_notes(follow=True, scale=True, scale_count=3)
    for vertical, auto, expected in [(True, True, "PSM 5"), (False, True, "4/6"),
                                    (False, False, "至少3")]:
        assert expected in ocr_dependency_notes(header=False, compare=True, rescue=False,
                                                auto_psm=auto, vertical=vertical)
    assert "未明确启用" in ocr_dependency_notes(header=False, compare=False, rescue=False,
                                              auto_psm=True, vertical=False)


def test_preflight_and_zoom_widget_are_wired():
    root = Path(schema.__file__).parent
    source = (root / "field_form_runtime.py").read_text(encoding="utf-8")
    assert source.index("validate_display_edits(edited_controls)") < source.index("for name, var in self.vars.items():")
    assert "values=review_zoom_steps()" in source
    validate_display_edits({})
