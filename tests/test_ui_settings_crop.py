from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

from picture_capture.crop.settings import (
    SINGLE_LINE_MERGE_KEY,
    UNLINED_LEFT_WHITE_PERCENT_KEY,
    UNLINED_FILTER_BLANK_KEY,
    UNLINED_FILTER_ENABLED_KEY,
)
from picture_capture.ui.settings import crop as settings_crop


ROOT = Path(__file__).resolve().parents[1]


def test_settings_crop_module_has_no_reverse_app_dependency() -> None:
    source = Path(settings_crop.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "picture_capture.app" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "picture_capture.app"}


def test_settings_crop_extraction_keeps_dialog_wrappers_and_save_boundary() -> None:
    app = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    helper = (
        ROOT / "src" / "picture_capture" / "ui" / "settings" / "crop.py"
    ).read_text(encoding="utf-8")

    settings_start = app.index("class SettingsDialog")
    settings_end = app.index("class ReviewWindow", settings_start)
    settings = app[settings_start:settings_end]

    for method, helper_name in (
        ("_crop_nonnegative_int", "crop_nonnegative_int"),
        ("_build_crop_settings_tab", "build_crop_settings_tab"),
        ("_crop_settings_payload", "crop_settings_payload"),
        ("_save_integrated_crop_settings", "save_integrated_crop_settings"),
    ):
        assert f"def {method}(" in settings
        assert f"_settings_crop_ui.{helper_name}(" in settings

    for field in (
        "general_top_y",
        "general_bottom_y",
        "entry_left_padding_x",
        "entry_right_padding_x",
        "integrate_illustrations",
        "polygon_margin",
        "parallel_workers",
    ):
        assert f'"{field}"' in helper
    assert "SINGLE_LINE_MERGE_KEY" in helper
    assert "save_merge_by_page(project_root, enabled)" not in helper
    assert "UNLINED_FILTER_ENABLED_KEY" in helper
    assert "UNLINED_FILTER_BLANK_KEY" in helper
    assert "UNLINED_LEFT_WHITE_PERCENT_KEY" in helper
    assert "save_unlined_filter_settings(" not in helper
    assert 'filter_master.configure(command=sync_unlined_filter_state)' in helper
    assert 'write_text_atomic(' in helper

    dialog_init = (ROOT / "src/picture_capture/ui/settings/dialog_initialization.py").read_text(encoding="utf-8")
    assert "_settings_dialog_initialization.initialize_settings_dialog(" in settings
    assert '(crop_tab, "切图")' in dialog_init
    assert '"crop": crop_tab' in dialog_init
    form = (ROOT / "src/picture_capture/ui/settings/field_form_runtime.py").read_text(encoding="utf-8")
    assert "_settings_field_form.save_settings(" in settings
    assert "self._save_integrated_crop_settings()" in form
    assert "CropSettingsDialog.CONFIG_NAME" in helper
    assert "CROP_SETTINGS_VERSION" in helper
    assert "SOURCE_COORDINATE_SPACE" in helper



class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


def _crop_dialog():
    return SimpleNamespace(
        crop_vars={
            "general_top_y": _Var("10"),
            "general_bottom_y": _Var("100"),
            "entry_left_padding_x": _Var("0"),
            "entry_right_padding_x": _Var("0"),
            "integrate_illustrations": _Var(True),
            "polygon_margin": _Var("0"),
            "parallel_workers": _Var("2"),
            SINGLE_LINE_MERGE_KEY: _Var(True),
            UNLINED_FILTER_ENABLED_KEY: _Var(True),
            UNLINED_FILTER_BLANK_KEY: _Var(True),
            UNLINED_LEFT_WHITE_PERCENT_KEY: _Var("62.5"),
        },
        _crop_specials={},
    )

def test_integrated_crop_payload_owns_single_line_merge_flag() -> None:
    dialog = _crop_dialog()
    payload = settings_crop.crop_settings_payload(dialog)

    assert payload[SINGLE_LINE_MERGE_KEY] is True
    assert payload[UNLINED_FILTER_ENABLED_KEY] is True
    assert payload[UNLINED_FILTER_BLANK_KEY] is True
    assert payload[UNLINED_LEFT_WHITE_PERCENT_KEY] == 62.5
    assert payload["parallel_workers"] == 2


def test_invalid_crop_threshold_does_not_write_default(tmp_path, monkeypatch):
    import pytest
    from picture_capture.models import AppSettings

    dialog = _crop_dialog()
    dialog.parent = SimpleNamespace(settings=AppSettings(), project=SimpleNamespace(root=tmp_path))
    writes = []
    monkeypatch.setattr(settings_crop, "write_text_atomic", lambda *a, **kw: writes.append(a))
    for bad in ("", "bad", "nan", "inf", "-1", "101"):
        dialog.crop_vars[UNLINED_LEFT_WHITE_PERCENT_KEY].value = bad
        with pytest.raises(ValueError, match="左侧连续白宽占比阈值"):
            settings_crop.save_integrated_crop_settings(dialog)
    assert writes == []


def test_crop_save_merges_only_edited_fields_and_preserves_section(tmp_path, monkeypatch):
    import json
    from picture_capture.models import AppSettings

    dialog = _crop_dialog()
    dialog._crop_saved_inputs = {k: str(v.get()) for k, v in dialog.crop_vars.items()}
    latest = settings_crop.crop_settings_payload(dialog)
    latest["entry_left_padding_x"] = 17
    latest["special_pages"] = {"page.png": {"top": 15, "bottom": 90}}
    dialog.parent = SimpleNamespace(
        settings=AppSettings(), project=SimpleNamespace(root=tmp_path),
        _load_crop_settings=lambda: latest,
    )
    dialog.crop_vars[SINGLE_LINE_MERGE_KEY].value = False
    writes = []
    monkeypatch.setattr(settings_crop, "qt_root", lambda root: root)
    monkeypatch.setattr(settings_crop, "write_text_atomic", lambda path, data, **kw: writes.append(json.loads(data)))
    settings_crop.save_integrated_crop_settings(dialog)
    assert len(writes) == 1
    assert writes[0][SINGLE_LINE_MERGE_KEY] is False
    assert writes[0]["entry_left_padding_x"] == 17
    assert writes[0]["special_pages"] == latest["special_pages"]


def test_crop_cross_field_validation_uses_latest_effective_bounds(tmp_path, monkeypatch):
    import json
    import pytest
    from picture_capture.models import AppSettings
    dialog = _crop_dialog()
    dialog._crop_saved_inputs = {k: str(v.get()) for k, v in dialog.crop_vars.items()}
    latest = settings_crop.crop_settings_payload(dialog)
    latest["general_bottom_y"] = 200
    dialog.parent = SimpleNamespace(settings=AppSettings(), project=SimpleNamespace(root=tmp_path),
                                    _load_crop_settings=lambda: latest)
    dialog.crop_vars["general_top_y"].value = "150"
    writes = []
    monkeypatch.setattr(settings_crop, "qt_root", lambda root: root)
    monkeypatch.setattr(settings_crop, "write_text_atomic", lambda path, data, **kw: writes.append(json.loads(data)))
    settings_crop.save_integrated_crop_settings(dialog)
    assert writes[-1]["general_top_y"] == 150
    assert writes[-1]["general_bottom_y"] == 200
    latest["general_bottom_y"] = 140
    with pytest.raises(ValueError, match="下边界"):
        settings_crop.save_integrated_crop_settings(dialog)
    assert len(writes) == 1


def test_failed_crop_publication_does_not_change_worker_count(tmp_path, monkeypatch):
    import pytest
    from picture_capture.models import AppSettings
    dialog = _crop_dialog()
    dialog.parent = SimpleNamespace(settings=AppSettings(crop_parallel_workers=1),
                                    project=SimpleNamespace(root=tmp_path))
    monkeypatch.setattr(settings_crop, "qt_root", lambda root: root)
    def fail(*args, **kwargs):
        raise OSError("publication failed")
    monkeypatch.setattr(settings_crop, "write_text_atomic", fail)
    with pytest.raises(OSError):
        settings_crop.save_integrated_crop_settings(dialog)
    assert dialog.parent.settings.crop_parallel_workers == 1


def test_crop_parallel_workers_range_remains_owned_by_crop_editor():
    import pytest
    dialog = _crop_dialog()
    dialog.crop_vars["parallel_workers"].value = "9"
    with pytest.raises(ValueError, match="切图并行进程数必须为 0–8"):
        settings_crop.crop_settings_payload(dialog)
