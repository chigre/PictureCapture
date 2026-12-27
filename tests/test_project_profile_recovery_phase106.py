"""Explicit route-bound recovery and consent are required for native saves."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.persistence import configuration_scope as scope
from picture_capture.persistence import file_publication as pub
from picture_capture.persistence import profile_pair_publication as pair
from picture_capture.persistence import project_storage as storage
from picture_capture.ui.controllers import project as ui


def interrupted(root, managed=False, committed=False):
    if managed:
        storage.ensure_project_storage(root, "test")
    targets = (storage.settings_path(root), storage.profile_path(root))
    token = "a" * 32
    backups = [p.with_name(f".{p.name}.{token}.bak") for p in targets]
    stages = [p.with_name(f".{p.name}.{'b' * 32}.tmp") for p in targets]
    for target, backup in zip(targets, backups):
        target.write_bytes(b"new")
        backup.write_bytes(b"old")
    marker = pub.journal_path(targets[0].parent, token,
                              "committed" if committed else "pending",
                              namespace="settings-profile")
    marker.write_text(json.dumps({"version": 1, "originals": [
        {"target": str(p), "backup": str(b), "existed": True}
        for p, b in zip(targets, backups)], "staged": [str(p) for p in stages]}),
        encoding="utf-8")
    return targets, marker


@pytest.mark.parametrize("managed", [False, True])
@pytest.mark.parametrize("committed", [False, True])
def test_recover_only_confirmed_active_route(tmp_path, managed, committed):
    targets, marker = interrupted(tmp_path, managed, committed)
    before = {p: p.read_bytes() for p in marker.parent.iterdir() if p.is_file()}
    plan = pair.inspect_project_profile_recovery(tmp_path)
    assert plan[0] == marker
    assert {p: p.read_bytes() for p in marker.parent.iterdir() if p.is_file()} == before
    pair.recover_project_profile_configuration(tmp_path, plan)
    assert all(p.read_bytes() == (b"new" if committed else b"old") for p in targets)
    assert not scope.project_configuration_journals(tmp_path)


def test_changed_marker_invalidates_consent(tmp_path):
    targets, marker = interrupted(tmp_path)
    plan = pair.inspect_project_profile_recovery(tmp_path)
    marker.write_bytes(marker.read_bytes() + b" ")
    with pytest.raises(RuntimeError, match="marker changed"):
        pair.recover_project_profile_configuration(tmp_path, plan)
    assert marker.exists() and all(p.read_bytes() == b"new" for p in targets)


def test_busy_writer_prevents_recovery(tmp_path):
    targets, marker = interrupted(tmp_path)
    plan = pair.inspect_project_profile_recovery(tmp_path)
    with scope.configuration_directory_scope(marker.parent, recovery=True):
        with pytest.raises(TimeoutError, match="Settings/Profile is busy"):
            pair.recover_project_profile_configuration(tmp_path, plan)
    assert marker.exists() and all(p.read_bytes() == b"new" for p in targets)


def test_inactive_and_multiple_routes_refuse_recovery(tmp_path):
    targets, marker = interrupted(tmp_path)
    storage.ensure_project_storage(tmp_path, "test")
    with pytest.raises(RuntimeError, match="route is ambiguous"):
        pair.inspect_project_profile_recovery(tmp_path)
    second = storage.storage_root(tmp_path) / marker.name
    second.write_bytes(marker.read_bytes())
    with pytest.raises(RuntimeError, match="Multiple"):
        pair.inspect_project_profile_recovery(tmp_path)
    assert marker.exists() and second.exists()


@pytest.mark.parametrize("answer", [False, True])
def test_manual_entry_requires_confirmation(tmp_path, monkeypatch, answer):
    targets, marker = interrupted(tmp_path)
    app = SimpleNamespace(project=None, loads=[], errors=[])
    app._load_project = lambda *args, **kwargs: app.loads.append((args, kwargs))
    app.show_error = lambda *args: app.errors.append(args)
    monkeypatch.setattr(ui.filedialog, "askdirectory", lambda **kw: str(tmp_path))
    def confirm(title, message, **kw):
        assert title == "恢复项目配置" and kw["default"] == "no"
        assert "\n\n" in message
        assert marker.exists()
        return answer
    monkeypatch.setattr(ui.messagebox, "askyesno", confirm)
    ui.ProjectController(app).open_project()
    assert bool(app.loads) is answer
    assert marker.exists() is not answer
    assert not app.errors


def test_live_project_cannot_be_recovered_from_selection(tmp_path):
    targets, marker = interrupted(tmp_path)
    app = SimpleNamespace(project=SimpleNamespace(root=tmp_path))
    with pytest.raises(RuntimeError, match="重新启动"):
        ui.ProjectController(app).confirm_configuration_recovery(tmp_path)
    assert marker.exists()


def test_other_open_project_does_not_block_explicit_recovery(tmp_path, monkeypatch):
    target_root = tmp_path / "target"
    target_root.mkdir()
    targets, marker = interrupted(target_root)
    active = SimpleNamespace(root=tmp_path / "other")
    app = SimpleNamespace(project=active)
    monkeypatch.setattr(ui.messagebox, "askyesno", lambda *a, **kw: True)
    assert ui.ProjectController(app).confirm_configuration_recovery(target_root)
    assert app.project is active
    assert not marker.exists()
    assert all(p.read_bytes() == b"old" for p in targets)


def test_project_switch_during_confirmation_preserves_marker(tmp_path, monkeypatch):
    targets, marker = interrupted(tmp_path)
    app = SimpleNamespace(project=None)
    def confirm(*args, **kwargs):
        app.project = SimpleNamespace(root=tmp_path)
        return True
    monkeypatch.setattr(ui.messagebox, "askyesno", confirm)
    with pytest.raises(RuntimeError, match="仍在使用"):
        ui.ProjectController(app).confirm_configuration_recovery(tmp_path)
    assert marker.exists() and all(p.read_bytes() == b"new" for p in targets)
