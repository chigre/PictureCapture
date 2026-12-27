"""Journal retirement must not hide an unconfirmed file removal."""
from pathlib import Path
import json

import pytest

from picture_capture.persistence import file_publication as pub


def _journal(root, state, *, existed):
    token = "b" * 32
    target = root / "target.txt"
    stage = root / ".target.txt.test.tmp"
    backup = root / f".target.txt.{token}.bak"
    journal = pub.journal_path(root, token, state, namespace="probe")
    target.write_bytes(b"new")
    if existed:
        backup.write_bytes(b"old")
    stage.write_bytes(b"stage")
    journal.write_text(json.dumps({"version": 1, "originals": [
        {"target": str(target), "backup": str(backup), "existed": existed}],
        "staged": [str(stage)]}), encoding="utf-8")
    return target, stage, backup, journal


@pytest.mark.parametrize("role", ["target", "stage", "journal"])
def test_pending_silent_removal_preserves_recovery_intent(tmp_path, monkeypatch, role):
    target, stage, backup, journal = _journal(tmp_path, "pending", existed=False)
    blocked = {"target": target, "stage": stage, "journal": journal}[role]
    native = Path.unlink
    def unlink(path, *args, **kwargs):
        if path != blocked:
            native(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", unlink)
        with pytest.raises(OSError, match="removal"):
            pub.recover_journal(journal, allowed_root=tmp_path)
        assert journal.exists() and blocked.exists()
    pub.recover_journal(journal, allowed_root=tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("role", ["backup", "stage", "journal"])
@pytest.mark.parametrize("defer", [False, True])
def test_committed_cleanup_remains_retryable(tmp_path, monkeypatch, role, defer):
    target, stage, backup, journal = _journal(tmp_path, "committed", existed=True)
    blocked = {"backup": backup, "stage": stage, "journal": journal}[role]
    native = Path.unlink
    def unlink(path, *args, **kwargs):
        if path != blocked:
            native(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", unlink)
        if defer:
            pub.recover_journal(journal, allowed_root=tmp_path, defer_committed_cleanup=True)
        else:
            with pytest.raises(OSError, match="removal"):
                pub.recover_journal(journal, allowed_root=tmp_path)
        assert journal.exists() and blocked.exists()
        assert target.read_bytes() == b"new"
    pub.recover_journal(journal, allowed_root=tmp_path)
    assert set(tmp_path.iterdir()) == {target}
    assert target.read_bytes() == b"new"


def test_live_rollback_failure_retains_journal_for_new_target(tmp_path, monkeypatch):
    targets = [tmp_path / "first.txt", tmp_path / "second.txt"]
    stages = [tmp_path / ".first.txt.test.tmp", tmp_path / ".second.txt.test.tmp"]
    for stage in stages:
        stage.write_bytes(b"new")
    native_replace = pub.os.replace
    native_unlink = Path.unlink
    def replace(source, target):
        if Path(source) == stages[1]:
            raise OSError("second publication failed")
        native_replace(source, target)
    def unlink(path, *args, **kwargs):
        if path != targets[0]:
            native_unlink(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(pub.os, "replace", replace)
        patch.setattr(Path, "unlink", unlink)
        with pytest.raises(RuntimeError, match="rollback failed"):
            pub.publish_file_transaction(list(zip(stages, targets)), namespace="probe",
                                         rollback_failure="rollback failed")
    journal, = tmp_path.glob(".probe-publish-*.pending.json")
    assert targets[0].read_bytes() == b"new"
    pub.recover_journal(journal, allowed_root=tmp_path)
    assert not list(tmp_path.iterdir())
