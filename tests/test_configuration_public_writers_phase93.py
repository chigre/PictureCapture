"""Actual public Settings/Profile writers must join the configuration fence."""
import pytest

from picture_capture.models import AppSettings
from picture_capture.profile.dictionary import write_project_profile


def test_public_writers_leave_both_files_untouched_when_journal_exists(tmp_path):
    settings_path = tmp_path / "settings.json"
    profile_path = tmp_path / "dictionary_profile.json"
    original = AppSettings(columns=2)
    original.to_json(settings_path)
    write_project_profile(profile_path, original, force=True)
    before = settings_path.read_bytes(), profile_path.read_bytes()
    journal = tmp_path / ".settings-profile-publish-broken.pending.json"
    journal.write_bytes(b"pending evidence")
    changed = AppSettings(columns=3)
    with pytest.raises(RuntimeError, match="Unresolved"):
        changed.to_json(settings_path)
    with pytest.raises(RuntimeError, match="Unresolved"):
        write_project_profile(profile_path, changed, force=True)
    assert (settings_path.read_bytes(), profile_path.read_bytes()) == before
    assert journal.read_bytes() == b"pending evidence"
