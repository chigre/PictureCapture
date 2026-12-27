"""Exclusive-scope pair pilot: real file faults and strict recovery roles."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from picture_capture.persistence import file_publication as pub
from picture_capture.persistence.profile_pair_publication import (
    publish_profile_pair, read_profile_pair, recover_profile_pair,
)


@pytest.mark.parametrize("name", ["settings.json", "picture_capture_settings.json"])
def test_pair_success_conflict_and_unchanged(tmp_path, name):
    assert read_profile_pair(tmp_path, name) == (None, None)
    new = (b'{"columns":2}', b'{"schema_version":3}')
    assert publish_profile_pair(tmp_path, name, expected=(None, None), payloads=new)
    assert read_profile_pair(tmp_path, name) == new
    assert not publish_profile_pair(tmp_path, name, expected=new, payloads=new)
    with pytest.raises(RuntimeError, match="changed"):
        publish_profile_pair(tmp_path, name, expected=(None, None), payloads=(b"bad", b"bad"))
    assert read_profile_pair(tmp_path, name) == new
    assert {p.name for p in tmp_path.iterdir()} == {name, "dictionary_profile.json"}


@pytest.mark.parametrize("fault", [1, 2, 3, 4, 5, 6])
def test_process_interruption_at_each_rename(tmp_path, fault):
    name = "settings.json"
    old, new = (b"old settings", b"old profile"), (b"new settings", b"new profile")
    publish_profile_pair(tmp_path, name, expected=(None, None), payloads=old)
    # Kill the child immediately after a real rename, not an exception that
    # would execute the normal rollback/finally blocks.
    code = """
import os, sys
from pathlib import Path
from picture_capture.persistence import file_publication as pub
from picture_capture.persistence.profile_pair_publication import publish_profile_pair
native = os.replace
count = 0
def replace(source, target):
    global count
    native(source, target)
    count += 1
    if count == int(sys.argv[2]):
        os._exit(91)
pub.os.replace = replace
publish_profile_pair(Path(sys.argv[1]), "settings.json",
    expected=(b"old settings", b"old profile"), payloads=(b"new settings", b"new profile"))
"""
    # The real package or isolated test checkout is the child import root.
    import picture_capture.persistence.profile_pair_publication as owner
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(Path(owner.__file__).resolve().parents[2]),
                                        env.get("PYTHONPATH", "")])
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path), str(fault)],
                            env=env, timeout=20, check=False)
    assert result.returncode == 91
    assert recover_profile_pair(tmp_path, name) == 1
    # Journal creation, two backups, two stages, then committed marker.
    assert read_profile_pair(tmp_path, name) == (new if fault == 6 else old)
    assert {p.name for p in tmp_path.iterdir()} == {name, "dictionary_profile.json"}


@pytest.mark.parametrize("role", ["foreign_target", "foreign_backup", "foreign_stage", "wrong_route"])
def test_recovery_rejects_unowned_roles(tmp_path, role):
    name = "settings.json"
    target = tmp_path / name
    profile = tmp_path / "dictionary_profile.json"
    foreign = tmp_path / "foreign.txt"
    for path in (target, profile, foreign):
        path.write_bytes(b"original")
    token = "a" * 32
    journal = pub.journal_path(tmp_path, token, namespace="settings-profile")
    targets = [target, profile]
    originals = [{"target": str(p), "backup": str(p.with_name(f".{p.name}.{token}.bak")),
                  "existed": False} for p in targets]
    stages = [str(p.with_name(f".{p.name}.{'b' * 32}.tmp")) for p in targets]
    if role == "foreign_target":
        originals[1] = {"target": str(foreign), "backup": str(foreign.with_name(f".{foreign.name}.{token}.bak")),
                        "existed": False}
    elif role == "foreign_backup":
        originals[1]["backup"] = str(profile.with_name(".dictionary_profile.json.foreign.bak"))
    elif role == "foreign_stage":
        stages[1] = str(tmp_path / ".foreign.tmp")
    else:
        name = "picture_capture_settings.json"
    journal.write_text(json.dumps({"version": 1, "originals": originals, "staged": stages}),
                       encoding="utf-8")
    with pytest.raises(ValueError):
        recover_profile_pair(tmp_path, name)
    assert all(path.read_bytes() == b"original" for path in (target, profile, foreign))
    assert journal.exists()


def test_conflict_during_staging_preserves_external_version(tmp_path, monkeypatch):
    name = "settings.json"
    original = (b"old settings", b"old profile")
    publish_profile_pair(tmp_path, name, expected=(None, None), payloads=original)
    from picture_capture.persistence import profile_pair_publication as owner
    native = owner._publish_temp_path
    def changed(target):
        stage = native(target)
        (tmp_path / name).write_bytes(b"external")
        return stage
    monkeypatch.setattr(owner, "_publish_temp_path", changed)
    with pytest.raises(RuntimeError, match="changed during preparation"):
        publish_profile_pair(tmp_path, name, expected=original, payloads=(b"new", b"new"))
    assert read_profile_pair(tmp_path, name) == (b"external", b"old profile")
    assert not list(tmp_path.glob(".*.tmp"))
