"""Settings save outcomes: independent post-publication UI effects."""
from types import SimpleNamespace

import pytest

from picture_capture.ui.settings.post_save_refresh import finish_saved_settings
from picture_capture.ui.settings.publication_guard import publication_warning
from picture_capture.ui.settings import lifecycle, crop


def fixture():
    calls = []
    parent = SimpleNamespace(
        sync_quick_settings=lambda: calls.append("sync"),
        redraw=lambda: calls.append("redraw"),
        status_var=SimpleNamespace(set=lambda message: calls.append(message)),
    )
    dialog = SimpleNamespace(parent=parent, destroy=lambda: calls.append("close"))
    messages = SimpleNamespace(showwarning=lambda *a, **kw: calls.append("warning"))
    return dialog, calls, messages


def test_successful_refresh():
    dialog, calls, messages = fixture()
    assert finish_saved_settings(dialog, reload_wordslist=lambda: calls.append("reload"),
                                 close=True, messagebox=messages)
    assert calls == ["reload", "sync", "redraw", "close"]
    assert not dialog._settings_refresh_warning
    assert not dialog._settings_wordslist_refresh_pending


@pytest.mark.parametrize("field", ["sync_quick_settings", "redraw"])
def test_ui_failure_preserves_success_and_attempts_remaining_callbacks(field):
    dialog, calls, messages = fixture()
    def fail():
        calls.append(field)
        raise RuntimeError("injected")
    setattr(dialog.parent, field, fail)
    assert finish_saved_settings(dialog, show_errors=True, messagebox=messages)
    assert "参数已保存" in dialog._settings_refresh_warning
    assert "injected" in dialog._settings_refresh_warning
    assert "warning" in calls
    assert ("redraw" if field == "sync_quick_settings" else "sync") in calls


def test_reload_dispatch_failure_then_refresh_retry():
    dialog, calls, messages = fixture()
    def fail():
        raise OSError("dispatch failed")
    assert finish_saved_settings(dialog, reload_wordslist=fail)
    assert dialog._settings_wordslist_refresh_pending
    assert "dispatch failed" in dialog._settings_refresh_warning
    assert finish_saved_settings(dialog, reload_wordslist=lambda: calls.append("reload"))
    assert not dialog._settings_wordslist_refresh_pending
    assert not dialog._settings_refresh_warning


def test_close_failure_is_not_unsaved_state():
    dialog, calls, messages = fixture()
    def fail():
        raise RuntimeError("close failed")
    dialog.destroy = fail
    assert finish_saved_settings(dialog, close=True, messagebox=messages)
    assert "close failed" in dialog._settings_refresh_warning


def test_reporting_failure_does_not_change_confirmed_outcome():
    dialog, calls, messages = fixture()
    def fail(*a, **kw):
        raise RuntimeError("UI teardown")
    dialog.parent.redraw = fail
    dialog.parent.status_var.set = fail
    messages.showwarning = fail
    assert finish_saved_settings(dialog, close=True, messagebox=messages)
    assert "UI teardown" in dialog._settings_refresh_warning
    assert "close" in calls


def form_fixture(tmp_path, monkeypatch):
    from picture_capture import app as gui
    from picture_capture.models import AppSettings
    dialog, calls, _ = fixture()
    settings = AppSettings()
    dialog.parent.settings = settings
    dialog.parent.image = None
    dialog.parent.project = SimpleNamespace(root=tmp_path)
    dialog.parent._request_wordslist_reload = lambda **kw: calls.append(("reload", kw))
    values = {"columns": str(settings.columns), "wordslist_path": settings.wordslist_path}
    dialog.vars = {k: SimpleNamespace(get=lambda name=k: values[name]) for k in values}
    dialog.SETTING_CHOICES, dialog.SETTING_LABELS = {}, {}
    dialog._casts = {"columns": int, "wordslist_path": str}
    dialog._settings_saved_inputs = dict(values)
    dialog._crop_saved_inputs, dialog.crop_vars = {}, {}
    dialog._rules_saved_text = ""
    dialog.rules_text = SimpleNamespace(get=lambda *_: "")
    dialog.save = lambda **kw: gui.SettingsDialog.save(dialog, **kw)
    path = tmp_path / "settings.json"
    rules = tmp_path / "rules.txt"
    rules.write_text("", encoding="utf-8")
    monkeypatch.setattr(gui, "settings_path", lambda root: path)
    monkeypatch.setattr(gui, "project_profile_path", lambda root: tmp_path / "profile.json")
    monkeypatch.setattr(gui, "headword_filter_rules_path", lambda *args: rules)
    monkeypatch.setattr(gui, "write_project_profile", lambda *a, **kw: calls.append("profile"))
    return dialog, calls, values, path


def test_real_form_confirmed_save_survives_redraw_failure_and_retries_without_writes(tmp_path, monkeypatch):
    import json
    dialog, calls, values, path = form_fixture(tmp_path, monkeypatch)
    settings = dialog.parent.settings
    new = settings.columns + 1
    values["columns"] = str(new)
    def fail():
        raise RuntimeError("redraw failed")
    dialog.parent.redraw = fail
    assert lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    assert settings.columns == json.loads(path.read_text(encoding="utf-8"))["columns"] == new
    assert dialog._settings_saved_inputs["columns"] == str(new)
    assert "redraw failed" in dialog._settings_refresh_warning
    assert not publication_warning(dialog)
    assert calls.count("profile") == 1
    assert not any(isinstance(c, tuple) and c[0] == "reload" for c in calls)
    committed = path.read_bytes()
    dialog.parent.redraw = lambda: calls.append("redraw")
    assert lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    assert not dialog._settings_refresh_warning
    assert path.read_bytes() == committed and calls.count("profile") == 1


def test_wordslist_path_change_dispatch_failure_retries_without_republishing(tmp_path, monkeypatch):
    dialog, calls, values, path = form_fixture(tmp_path, monkeypatch)
    values["wordslist_path"] = "new.txt"
    def fail(**kw):
        raise OSError("worker start failed")
    dialog.parent._request_wordslist_reload = fail
    assert lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    assert dialog.parent.settings.wordslist_path == "new.txt"
    assert dialog._settings_wordslist_refresh_pending and not publication_warning(dialog)
    before = path.read_bytes()
    dialog.parent._request_wordslist_reload = lambda **kw: calls.append(("reload", kw))
    assert lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    assert not dialog._settings_wordslist_refresh_pending
    assert path.read_bytes() == before and calls.count("profile") == 1
    assert ("reload", {"persist": False, "redraw": False}) in calls


def test_crop_validation_error_does_not_fence_project_or_mutate_disk(tmp_path, monkeypatch):
    dialog, calls, values, path = form_fixture(tmp_path, monkeypatch)
    original = dialog.parent.settings.columns
    values["columns"] = str(original + 1)
    dialog.crop_vars = {"general_top_y": SimpleNamespace(get=lambda: "invalid")}
    dialog._save_integrated_crop_settings = lambda: crop.save_integrated_crop_settings(dialog)
    def reject(*a, **kw):
        raise ValueError("invalid crop input")
    monkeypatch.setattr(crop, "crop_settings_payload", reject)
    assert not lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    assert dialog._last_settings_error == "invalid crop input"
    assert not publication_warning(dialog)
    assert dialog.parent.settings.columns == original and not path.exists()
    assert "profile" not in calls
    # Corrected draft must remain saveable without reopening the project.
    dialog._save_integrated_crop_settings = lambda: calls.append("crop")
    assert lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    assert path.exists() and "crop" in calls


def test_autosave_status_does_not_hide_refresh_warning():
    from picture_capture.models import AppSettings
    dialog, calls, _ = fixture()
    dialog.parent.settings = AppSettings()
    dialog._settings_save_status_var = SimpleNamespace(set=calls.append)
    dialog._settings_refresh_warning = "参数已保存；界面刷新未完成"
    dialog.save = lambda **kw: True
    lifecycle.run_autosave(dialog)
    assert calls[-1] == dialog._settings_refresh_warning
