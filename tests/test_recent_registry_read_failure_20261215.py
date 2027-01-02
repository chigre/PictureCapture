"""Transient registry read errors cannot turn existing history into empty history."""
import errno
import json
from pathlib import Path

import pytest

from picture_capture.project import recent_projects as owner


@pytest.mark.parametrize("action", ["touch", "pin", "remove"])
@pytest.mark.parametrize("code", [errno.EIO, errno.EACCES])
def test_registry_read_failure_preserves_previous_bytes(tmp_path, monkeypatch, action, code):
    registry = tmp_path / "recent_projects.json"
    project = tmp_path.resolve() / "original"
    data = [{"path": str(project), "pinned": True, "last_page": "42.png"}]
    registry.write_text(json.dumps(data), encoding="utf-8")
    before = registry.read_bytes()
    read = Path.read_text
    failure = OSError(code, "temporary registry read error")

    def fail(path, *args, **kwargs):
        if path == registry:
            raise failure
        return read(path, *args, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "read_text", fail)
        with pytest.raises(OSError) as caught:
            if action == "touch":
                owner.touch_recent_project(tmp_path / "new", registry)
            elif action == "pin":
                owner.set_recent_project_pinned(project, False, registry)
            else:
                owner.remove_recent_project(project, registry)
        assert caught.value is failure
        assert owner.load_recent_projects(registry) == []
    assert registry.read_bytes() == before
    assert not list(tmp_path.glob(".*.tmp"))
    rows = owner.touch_recent_project(tmp_path / "new", registry)
    assert len(rows) == 2 and rows[1] == data[0]


def test_missing_registry_still_creates_first_entry(tmp_path):
    registry = tmp_path / "missing.json"
    rows = owner.touch_recent_project(tmp_path / "new", registry)
    assert len(rows) == 1
    assert json.loads(registry.read_text(encoding="utf-8")) == rows


def test_legacy_fallback_when_primary_is_missing(tmp_path, monkeypatch):
    registry = tmp_path / "recent_projects.json"
    legacy = tmp_path / "legacy.json"
    row = {"path": str(tmp_path.resolve() / "original"), "pinned": True}
    legacy.write_text(json.dumps([row]), encoding="utf-8")
    monkeypatch.setattr(owner, "default_recent_projects_path", lambda: registry)
    monkeypatch.setattr(owner, "legacy_user_config_files", lambda name: (legacy,))
    rows = owner.touch_recent_project(tmp_path / "new")
    assert len(rows) == 2 and rows[1] == row
    assert json.loads(registry.read_text(encoding="utf-8")) == rows


@pytest.mark.parametrize("rows", [[], [{"path": "/example", "pinned": True}]])
def test_current_registry_never_discovers_legacy_paths(tmp_path, monkeypatch, rows):
    registry = tmp_path / "recent_projects.json"
    registry.write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setattr(owner, "default_recent_projects_path", lambda: registry)
    monkeypatch.setattr(owner, "legacy_user_config_files",
                        lambda _: pytest.fail("current registry needs no legacy discovery"))
    assert owner._load_recent_projects(None, include_card_cache=False) == rows
