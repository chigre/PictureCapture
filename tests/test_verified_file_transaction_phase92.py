"""A returned rename is not a confirmed transaction or rollback."""
import os

import pytest

from picture_capture.persistence import file_publication as pub


def _fixture(root):
    targets = [root / "settings.json", root / "dictionary_profile.json"]
    stages = [root / ".settings.json.test.tmp", root / ".dictionary_profile.json.test.tmp"]
    for i, (target, stage) in enumerate(zip(targets, stages)):
        target.write_bytes(f"old-{i}".encode())
        stage.write_bytes(f"new-{i}".encode())
    return targets, stages


@pytest.mark.parametrize("fault", ["journal", "backup", "stage", "commit"])
def test_silent_noop_rename_cannot_commit(tmp_path, monkeypatch, fault):
    targets, stages = _fixture(tmp_path)
    native = os.replace
    triggered = []
    def replace(source, target):
        source, target = pub.Path(source), pub.Path(target)
        fail = ((fault == "journal" and target.name.endswith(".pending.json"))
                or (fault == "backup" and source == targets[1] and target.name.endswith(".bak"))
                or (fault == "stage" and source == stages[1])
                or (fault == "commit" and target.name.endswith(".committed.json")))
        if fail and not triggered:
            triggered.append(True)
            return
        native(source, target)
    monkeypatch.setattr(pub.os, "replace", replace)
    with pytest.raises(RuntimeError):
        pub.publish_file_transaction(list(zip(stages, targets)), namespace="probe",
                                     rollback_failure="rollback failed")
    assert triggered
    assert [target.read_bytes() for target in targets] == [b"old-0", b"old-1"]
    assert not list(tmp_path.glob(".probe-publish-*.json"))
    assert not list(tmp_path.glob("*.bak"))


def test_noop_rollback_preserves_journal_and_recovery_copy(tmp_path, monkeypatch):
    targets, stages = _fixture(tmp_path)
    native = os.replace
    def replace(source, target):
        source, target = pub.Path(source), pub.Path(target)
        if source == stages[1]:
            raise OSError("injected stage failure")
        if source.name.endswith(".bak") and target == targets[1]:
            return
        native(source, target)
    with monkeypatch.context() as patch:
        patch.setattr(pub.os, "replace", replace)
        with pytest.raises(RuntimeError, match="rollback failed"):
            pub.publish_file_transaction(list(zip(stages, targets)), namespace="probe",
                                         rollback_failure="rollback failed")
    journals = list(tmp_path.glob(".probe-publish-*.pending.json"))
    assert len(journals) == 1
    assert list(tmp_path.glob(".*.bak"))
    pub.recover_journal(journals[0], allowed_root=tmp_path)
    assert [target.read_bytes() for target in targets] == [b"old-0", b"old-1"]
    assert not list(tmp_path.glob(".probe-publish-*.json"))


def test_success_and_missing_original(tmp_path):
    targets, stages = _fixture(tmp_path)
    targets[1].unlink()
    pub.publish_file_transaction(list(zip(stages, targets)), namespace="probe",
                                 rollback_failure="rollback failed")
    assert [target.read_bytes() for target in targets] == [b"new-0", b"new-1"]
    assert set(tmp_path.iterdir()) == set(targets)


def test_commit_move_then_exception_does_not_roll_back(tmp_path, monkeypatch):
    targets, stages = _fixture(tmp_path)
    native = os.replace
    def replace(source, target):
        native(source, target)
        if pub.Path(target).name.endswith(".committed.json"):
            raise OSError("commit result uncertain")
    monkeypatch.setattr(pub.os, "replace", replace)
    with pytest.raises(OSError, match="commit result uncertain"):
        pub.publish_file_transaction(list(zip(stages, targets)), namespace="probe",
                                     rollback_failure="rollback failed")
    assert [target.read_bytes() for target in targets] == [b"new-0", b"new-1"]
    assert set(tmp_path.iterdir()) == set(targets)


@pytest.mark.parametrize("fault", ["copied_marker", "foreign_marker"])
def test_ambiguous_commit_retains_all_recovery_copies(tmp_path, monkeypatch, fault):
    targets, stages = _fixture(tmp_path)
    native = os.replace
    def replace(source, target):
        source, target = pub.Path(source), pub.Path(target)
        if target.name.endswith(".committed.json"):
            if fault == "copied_marker":
                target.write_bytes(source.read_bytes())
                return
            native(source, target)
            target.write_bytes(b"unverified marker")
            return
        native(source, target)
    monkeypatch.setattr(pub.os, "replace", replace)
    with pytest.raises(RuntimeError, match="Ambiguous publication"):
        pub.publish_file_transaction(list(zip(stages, targets)), namespace="probe",
                                     rollback_failure="rollback failed")
    assert [target.read_bytes() for target in targets] == [b"new-0", b"new-1"]
    assert sorted(path.read_bytes() for path in tmp_path.glob(".*.bak")) == [b"old-0", b"old-1"]
    assert len(list(tmp_path.glob(".probe-publish-*.committed.json"))) == 1
    assert len(list(tmp_path.glob(".probe-publish-*.pending.json"))) == (fault == "copied_marker")


@pytest.mark.parametrize("state", ["pending", "committed"])
def test_reopen_refuses_two_marker_states_before_any_mutation(tmp_path, state):
    targets, stages = _fixture(tmp_path)
    token = "c" * 32
    backups = [p.with_name(f".{p.name}.{token}.bak") for p in targets]
    for backup in backups:
        backup.write_bytes(b"recovery copy")
    payload = {"version": 1, "originals": [
        {"target": str(target), "backup": str(backup), "existed": True}
        for target, backup in zip(targets, backups)
    ], "staged": [str(stage) for stage in stages]}
    for marker in ("pending", "committed"):
        pub._write_journal(pub.journal_path(tmp_path, token, marker, namespace="probe"), payload)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ValueError, match="Ambiguous publication journal states"):
        pub.recover_journal(pub.journal_path(tmp_path, token, state, namespace="probe"),
                            allowed_root=tmp_path)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
