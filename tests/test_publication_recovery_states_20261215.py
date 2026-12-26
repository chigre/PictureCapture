"""Pending recovery must preserve evidence of inconsistent original states."""
import json

import pytest

from picture_capture.persistence import file_publication as owner


def _record(root, name, existed):
    return {"target": str(root / name), "backup": str(root / ("." + name + ".test.bak")),
            "existed": existed}


@pytest.mark.parametrize("bounded", [False, True])
@pytest.mark.parametrize("fault", ["missing_original", "unexpected_backup"])
def test_inconsistent_pending_state_preserves_all_files(tmp_path, bounded, fault):
    first = _record(tmp_path, "a_WW_001.png", fault == "missing_original")
    second = _record(tmp_path, "b_WW_001.png", True)
    stage = tmp_path / ".stage.tmp"
    stage.write_bytes(b"staged")
    (tmp_path / "b_WW_001.png").write_bytes(b"new")
    (tmp_path / ".b_WW_001.png.test.bak").write_bytes(b"old")
    if fault == "unexpected_backup":
        (tmp_path / "a_WW_001.png").write_bytes(b"new a")
        (tmp_path / ".a_WW_001.png.test.bak").write_bytes(b"unexpected a")
    journal = tmp_path / ".crop-publish-test.pending.json"
    journal.write_text(json.dumps({"version": 1, "originals": [first, second],
                                   "staged": [str(stage)]}), encoding="utf-8")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ValueError):
        owner.recover_journal(journal, allowed_root=tmp_path if bounded else None)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


@pytest.mark.parametrize("bounded", [False, True])
@pytest.mark.parametrize("state", ["unmoved", "backed_up", "new_output"])
def test_legitimate_pending_recovery_keeps_contract(tmp_path, bounded, state):
    target = tmp_path / "a_WW_001.png"
    backup = tmp_path / ".a_WW_001.png.test.bak"
    stage = tmp_path / ".stage.tmp"
    stage.write_bytes(b"staged")
    if state == "unmoved":
        target.write_bytes(b"old")
    elif state == "backed_up":
        backup.write_bytes(b"old")
    else:
        target.write_bytes(b"new")
    journal = tmp_path / ".crop-publish-test.pending.json"
    journal.write_text(json.dumps({"version": 1, "originals": [
        _record(tmp_path, target.name, state != "new_output")],
        "staged": [str(stage)]}), encoding="utf-8")
    owner.recover_journal(journal, allowed_root=tmp_path if bounded else None)
    assert not journal.exists() and not stage.exists() and not backup.exists()
    if state == "new_output":
        assert not target.exists()
    else:
        assert target.read_bytes() == b"old"
