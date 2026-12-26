from __future__ import annotations

from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_NAMES = (
    "FIELDS",
    "PROFILE_FIELD_GROUPS",
    "PROFILE_CHECKS",
    "FIELD_GROUPS",
    "CHECK_GROUPS",
    "OCR_LANGUAGES",
    "SETTING_LABELS",
    "SETTING_HELP",
    "COMMON_FIELDS",
    "NORMAL_COMMON_FIELDS",
    "NORMAL_ADVANCED_FIELDS",
    "OCR_COMMON_FIELDS",
    "OCR_ADVANCED_FIELDS",
    "DISPLAY_FIELDS",
    "PROJECT_RUNTIME_FIELDS",
    "EXPERT_FIELDS",
    "SETTING_UNITS",
    "SETTING_SPIN",
    "SETTING_HELP_IMAGES",
    "SETTING_CHOICES",
    "CHECK_HELP",
    "NORMAL_CHECKS",
    "OCR_COMMON_CHECKS",
    "OCR_ADVANCED_CHECKS",
    "DISPLAY_STYLE_CHECKS",
    "DISPLAY_CHECKS",
)


def test_settings_schema_is_ui_free_and_complete() -> None:
    schema = ROOT / "src" / "picture_capture" / "ui" / "settings" / "schema.py"
    source = schema.read_text(encoding="utf-8")

    assert "tkinter" not in source
    assert "picture_capture.app" not in source
    for name in SCHEMA_NAMES:
        assert f"{name} =" in source


def test_settings_dialog_uses_same_schema_objects_before_runtime_extensions() -> None:
    names = repr(SCHEMA_NAMES)
    code = (
        "from picture_capture.app import SettingsDialog; "
        "from picture_capture.ui.settings import schema; "
        f"names={names}; "
        "assert all(getattr(SettingsDialog, n) is getattr(schema, n) for n in names)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_settings_dialog_keeps_metadata_compatibility_aliases_in_app() -> None:
    app_source = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    assert "from .ui.settings import schema as _settings_schema" in app_source
    for name in SCHEMA_NAMES:
        assert f"    {name} = _settings_schema.{name}" in app_source


def test_task_navigation_keeps_all_tab_keys_and_single_ocr_size_owner():
    from picture_capture.ui.settings import schema
    source = (Path(schema.__file__).parent / "dialog_initialization.py").read_text(encoding="utf-8")
    for group in ("项目与版面", "识别与标注", "校对与输出", "诊断与高级"):
        assert group in source
    assert 'common, "逐页版面适配", shared_layout_checks' in source
    assert 'if item not in shared_layout_checks' in source
    assert "paddle_max_input_side" in schema.OCR_ADVANCED_FIELDS
    assert "paddle_max_input_side" not in schema.PROJECT_RUNTIME_FIELDS


def test_shared_geometry_and_ocr_language_have_single_settings_center_owner():
    from picture_capture.ui.settings import schema

    groups = (schema.COMMON_FIELDS, schema.NORMAL_COMMON_FIELDS,
              schema.NORMAL_ADVANCED_FIELDS, schema.OCR_COMMON_FIELDS,
              schema.OCR_ADVANCED_FIELDS, schema.SEPARATOR_Y_FIELDS,
              schema.DISPLAY_FIELDS, schema.PROJECT_RUNTIME_FIELDS, schema.EXPERT_FIELDS)
    for name in ("character_height", "row_padding", "ocr_language"):
        assert name in schema.COMMON_FIELDS
        assert sum(group.count(name) for group in groups) == 1
        assert sum(field == name for _, field, _ in schema.FIELDS) == 1
    assert {"body_indent", "horizontal_tolerance"} <= set(schema.NORMAL_COMMON_FIELDS)
    assert {"paddle_preprocessing", "paddle_band_width_ratio", "paddle_left_tolerance"} <= set(schema.OCR_COMMON_FIELDS)
    source = (Path(schema.__file__).parent / "dialog_initialization.py").read_text(encoding="utf-8")
    assert "典型行高与行间空白统一在【常用 → 常用版面参数】调整" in source
    assert "OCR 语言统一在【常用 → 常用版面参数】调整" in source
