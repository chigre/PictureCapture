"""Settings Center uncertainty fence and actual UI text readback regression."""
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from picture_capture.ui.settings import lifecycle
from picture_capture.ui.settings.publication_guard import (
    publication_warning, mark_publication_uncertain,
)


@dataclass
class Project:
    root: str


def test_project_identity_fence_survives_new_dialog_but_not_new_project():
    parent = SimpleNamespace(project=Project("book"))
    old = SimpleNamespace(parent=parent)
    assert publication_warning(old) == ""
    mark_publication_uncertain(old, "uncertain")
    assert publication_warning(SimpleNamespace(parent=parent)) == "uncertain"
    parent.project = Project("book")  # Equal value, distinct loaded object.
    assert publication_warning(old) == "uncertain"
    assert publication_warning(SimpleNamespace(parent=parent)) == ""


def test_projectless_and_other_parent_fences_are_local():
    parent = SimpleNamespace(project=None)
    old = SimpleNamespace(parent=parent)
    mark_publication_uncertain(old, "uncertain")
    assert publication_warning(old) == "uncertain"
    assert publication_warning(SimpleNamespace(parent=parent)) == ""
    project = Project("book")
    one = SimpleNamespace(parent=SimpleNamespace(project=project))
    two = SimpleNamespace(parent=SimpleNamespace(project=project))
    mark_publication_uncertain(one, "uncertain")
    assert publication_warning(two) == ""


def test_pending_autosave_and_lifecycle_retry_are_blocked():
    calls = []
    dialog = SimpleNamespace(
        parent=SimpleNamespace(project=Project("book")),
        _autosave_ready=True, _autosave_job="pending",
        after_cancel=lambda job: calls.append(("cancel", job)),
        after=lambda *_: pytest.fail("scheduled a fenced write"),
        save=lambda **_: pytest.fail("attempted a fenced write"),
        _settings_save_status_var=SimpleNamespace(set=lambda value: calls.append(value)),
    )
    mark_publication_uncertain(dialog, "uncertain")
    lifecycle.schedule_autosave(dialog)
    assert dialog._autosave_job is None
    assert ("cancel", "pending") in calls
    lifecycle.run_autosave(dialog)
    assert dialog._last_settings_error == "uncertain"
    assert "自动保存暂停" in calls[-1]


def test_profile_failure_fences_actual_form_and_preserves_draft(tmp_path, monkeypatch):
    from picture_capture import app as gui
    from picture_capture.models import AppSettings

    settings = AppSettings()
    before = settings.columns
    parent = SimpleNamespace(settings=settings, image=None,
                             project=SimpleNamespace(root=tmp_path))
    values = {"columns": "3" if before != 3 else "4"}
    path = tmp_path / "settings.json"
    writes = []
    monkeypatch.setattr(gui, "settings_path", lambda root: path)
    monkeypatch.setattr(gui, "project_profile_path", lambda root: tmp_path / "profile.json")

    def fail(*args, **kwargs):
        writes.append("profile")
        raise OSError("injected Profile write failure")

    monkeypatch.setattr(gui, "write_project_profile", fail)

    def create_dialog():
        result = SimpleNamespace(
            parent=parent, vars={"columns": SimpleNamespace(get=lambda: values["columns"])},
            SETTING_CHOICES={}, SETTING_LABELS={}, _casts={"columns": int},
            _settings_saved_inputs={"columns": str(before)},
            _crop_saved_inputs={}, crop_vars={}, _rules_saved_text="",
            rules_text=SimpleNamespace(get=lambda *_: ""),
        )
        result.save = lambda **kwargs: gui.SettingsDialog.save(result, **kwargs)
        return result

    dialog = create_dialog()
    assert not lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    assert path.exists() and writes == ["profile"]
    assert settings.columns == before
    assert "部分配置文件可能已写入" in publication_warning(dialog)
    assert dialog.vars["columns"].get() == values["columns"]
    committed = path.read_bytes()
    assert not dialog.save(close=False, show_errors=False)
    assert not create_dialog().save(close=False, show_errors=False)
    assert writes == ["profile"] and path.read_bytes() == committed


@pytest.mark.parametrize("word,expected", [
    ("啁𠯩", "啁𠯩"),
    ("cafe\u0301", "cafe\u0301"),
    ("𠀀🧪", "𠀀🧪"),
    ("a#b", "a＃b"),
    ("a\u2028b", "a b"),
    ("a\u0085b", "a b"),
    ("a\t中", "a\t中"),
])
def test_tk_entry_to_pdic_unicode_when_display_available(tmp_path, word, expected):
    import tkinter as tk
    from tkinter import ttk
    from picture_capture.io.formats import serialize_pdic_text, parse_pdic_bytes
    from picture_capture.models import Entry
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display not available")
    try:
        root.withdraw()
        var = tk.StringVar(root, value="")
        editor = ttk.Entry(root, textvariable=var)
        editor.insert(0, word)
        root.update_idletasks()
        assert editor.get() == var.get() == word
        payload = serialize_pdic_text(
            [Entry(word=editor.get(), x=15, y=32)], 200, ("001", "@", "@"))
        row, = parse_pdic_bytes(tmp_path / "page.pdic", payload.encode("utf-8"))
        assert row.word == expected and (row.x, row.y) == (15, 32)
    finally:
        root.destroy()
