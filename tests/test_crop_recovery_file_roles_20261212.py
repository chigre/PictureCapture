"""Persisted crop recovery validates all file roles before mutating disk."""
import json

import pytest

from picture_capture.crop.publish import (
    _journal_path, _write_journal, recover_incomplete_crop_publications,
)


def fixture(root):
    qt = root / "QT"
    folder = qt / "PWW"
    folder.mkdir(parents=True)
    target = folder / "page_WW_001.png"
    backup = folder / ".page_WW_001.png.fixture.bak"
    staged = folder / ".page_WW_001.png.fixture.tmp"
    pdic = qt / "page.PDIC"
    for path, data in [(target, b"new"), (backup, b"old"), (staged, b"staged"), (pdic, b"markers")]:
        path.write_bytes(data)
    return folder, target, backup, staged, pdic


@pytest.mark.parametrize("state", ["pending", "committed"])
@pytest.mark.parametrize("fault", ["target", "backup", "stage", "alias", "boolean", "relative"])
def test_invalid_roles_preserve_every_file_and_journal(tmp_path, state, fault):
    folder, target, backup, staged, pdic = fixture(tmp_path)
    record = {"target": str(target), "backup": str(backup), "existed": True}
    payload = {"version": 1, "originals": [record], "staged": [str(staged)]}
    if fault == "target":
        record.update(target=str(pdic), backup=str(pdic.with_name(".page.PDIC.fixture.bak")), existed=False)
    elif fault == "backup":
        record["backup"] = str(pdic)
    elif fault == "stage":
        payload["staged"].append(str(pdic))
    elif fault == "alias":
        payload["staged"].append(str(target))
    elif fault == "boolean":
        record["existed"] = 0
    else:
        record["target"] = "page_WW_001.png"
    journal = _journal_path(folder, "fixture", state)
    _write_journal(journal, payload)
    before = {p: p.read_bytes() for p in (target, backup, staged, pdic, journal)}
    with pytest.raises(ValueError):
        recover_incomplete_crop_publications(tmp_path)
    assert {p: p.read_bytes() for p in before} == before


def test_duplicate_key_preserves_originals(tmp_path):
    folder, target, backup, staged, pdic = fixture(tmp_path)
    journal = _journal_path(folder, "fixture", "pending")
    journal.write_text('{"version":1,"originals":[],"originals":[],"staged":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        recover_incomplete_crop_publications(tmp_path)
    assert target.read_bytes() == b"new"
    assert pdic.read_bytes() == b"markers"
    assert journal.exists()


@pytest.mark.parametrize("state,expected", [("pending", b"old"), ("committed", b"new")])
def test_valid_recovery_retains_original_contract(tmp_path, state, expected):
    folder, target, backup, staged, pdic = fixture(tmp_path)
    journal = _journal_path(folder, "fixture", state)
    _write_journal(journal, {"version": 1, "originals": [
        {"target": str(target), "backup": str(backup), "existed": True}
    ], "staged": [str(staged)]})
    assert recover_incomplete_crop_publications(tmp_path) == 1
    assert target.read_bytes() == expected
    assert pdic.read_bytes() == b"markers"
    assert not backup.exists() and not staged.exists() and not journal.exists()


def test_pending_suffix_is_authoritative_even_with_committed_word_in_token(tmp_path):
    folder, target, backup, staged, pdic = fixture(tmp_path)
    journal = _journal_path(folder, "fixture.committed.token", "pending")
    _write_journal(journal, {"version": 1, "originals": [
        {"target": str(target), "backup": str(backup), "existed": True}
    ], "staged": [str(staged)]})
    assert recover_incomplete_crop_publications(tmp_path) == 1
    assert target.read_bytes() == b"old"
    assert pdic.read_bytes() == b"markers"
