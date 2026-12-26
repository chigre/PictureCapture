"""A temporary-file cleanup error must not mask the registry save outcome."""
import errno
import json
from pathlib import Path

import pytest

from picture_capture.project import recent_projects as owner


@pytest.mark.parametrize("stage", ["write", "replace", "success"])
def test_registry_cleanup_preserves_save_outcome(tmp_path, monkeypatch, stage):
    target = tmp_path / "recent_projects.json"
    target.write_bytes(b"previous registry")
    rows = [{"path": "new", "pinned": True, "card_cache": {"volatile": True}}]
    failure = OSError(errno.EIO, "primary registry failure")
    unlink = Path.unlink
    attempts = []

    def deny_cleanup(path, *args, **kwargs):
        if path.parent == tmp_path and path.name.startswith(".recent_projects.json."):
            attempts.append(path)
            raise PermissionError(errno.EACCES, "temporary cleanup denied")
        return unlink(path, *args, **kwargs)

    def fail(*args, **kwargs):
        raise failure

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "unlink", deny_cleanup)
        if stage == "write":
            scoped.setattr(owner.os, "fsync", fail)
        elif stage == "replace":
            scoped.setattr(owner.os, "replace", fail)
        if stage == "success":
            owner.save_recent_projects(rows, target)
            assert json.loads(target.read_text(encoding="utf-8")) == [
                {"path": "new", "pinned": True},
            ]
        else:
            with pytest.raises(OSError) as caught:
                owner.save_recent_projects(rows, target)
            assert caught.value is failure
            assert target.read_bytes() == b"previous registry"
    assert len(attempts) == 1
    for path in attempts:
        path.unlink(missing_ok=True)
    owner.save_recent_projects(rows, target)
    assert json.loads(target.read_text(encoding="utf-8")) == [{"path": "new", "pinned": True}]
    assert not list(tmp_path.glob(".*.tmp"))
