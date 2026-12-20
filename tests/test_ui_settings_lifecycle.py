from __future__ import annotations

import ast
from pathlib import Path

from picture_capture.ui.settings import lifecycle as settings_lifecycle


ROOT = Path(__file__).resolve().parents[1]


def test_settings_lifecycle_module_has_no_reverse_app_dependency() -> None:
    source = Path(settings_lifecycle.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "picture_capture.app" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "picture_capture.app"}


def test_settings_lifecycle_extraction_keeps_dialog_wrappers_and_save_boundary() -> None:
    app = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    helper = (
        ROOT / "src" / "picture_capture" / "ui" / "settings" / "lifecycle.py"
    ).read_text(encoding="utf-8")

    settings_start = app.index("class SettingsDialog")
    settings_end = app.index("class ReviewWindow", settings_start)
    settings = app[settings_start:settings_end]

    for method, helper_name in (
        ("_schedule_autosave", "schedule_autosave"),
        ("_run_autosave", "run_autosave"),
        ("_validate_settings_now", "validate_settings_now"),
        ("_close_validated", "close_validated"),
    ):
        assert f"def {method}(" in settings
        assert f"_settings_lifecycle_ui.{helper_name}(" in settings

    assert "def save(" in settings
    assert "dialog.save(close=close, show_errors=show_errors)" in helper
    assert "_save_without_partial_settings(dialog, close=False, show_errors=False)" in helper
    assert "_save_without_partial_settings(dialog, close=False, show_errors=True)" in helper
    assert "_save_without_partial_settings(dialog, close=True, show_errors=False)" in helper
    assert "dialog.after(450, dialog._run_autosave)" in helper



def test_invalid_filter_rules_do_not_publish_integrated_crop_settings(monkeypatch):
    from dataclasses import asdict
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings

    settings = AppSettings()
    before = asdict(settings)
    writes = []
    def reject_rules(*_args):
        raise ValueError("invalid test filter rule")
    monkeypatch.setattr(gui, "parse_headword_filter_rules", reject_rules)
    parent = SimpleNamespace(settings=settings, image=None, project=None)
    dialog = SimpleNamespace(
        parent=parent, vars={"columns": SimpleNamespace(get=lambda: "3")},
        SETTING_CHOICES={}, _casts={"columns": int},
        _current_profile_key=lambda: settings.dictionary_profile_id,
        rules_text=SimpleNamespace(get=lambda *_args: "bad"),
        _save_integrated_crop_settings=lambda: writes.append("crop"),
    )
    dialog.save = lambda **kwargs: gui.SettingsDialog.save(dialog, **kwargs)
    assert not settings_lifecycle._save_without_partial_settings(
        dialog, close=False, show_errors=False,
    )
    assert dialog._last_settings_error == "invalid test filter rule"
    assert not writes
    assert asdict(settings) == before
