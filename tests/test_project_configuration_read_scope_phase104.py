"""ProjectState.open must participate in the live configuration writer lock."""
import pytest

from picture_capture.models import AppSettings, ProjectState
from picture_capture.persistence import configuration_scope as scope, project_storage as storage
from picture_capture.profile import dictionary, settings_model


@pytest.mark.parametrize("kind", ["settings", "profile"])
@pytest.mark.parametrize("managed", [False, True])
def test_busy_configuration_rejects_project_open(tmp_path, kind, managed):
    if managed:
        storage.ensure_project_storage(tmp_path, "test")
    settings = AppSettings(columns=3)
    if kind == "settings":
        path = storage.settings_path(tmp_path)
        settings.to_json(path)
    else:
        path = storage.profile_path(tmp_path)
        dictionary.write_project_profile(path, settings, force=True)
    before = path.read_bytes()
    with scope.configuration_directory_scope(path.parent):
        with pytest.raises(TimeoutError, match="Settings/Profile is busy"):
            ProjectState.open(tmp_path)
    assert path.read_bytes() == before
    opened = ProjectState.open(tmp_path)
    assert opened.settings.columns == 3
    assert path.read_bytes() == before


@pytest.mark.parametrize("kind", ["settings", "profile"])
def test_profile_fallback_runs_inside_shared_lock(tmp_path, monkeypatch, kind):
    if kind == "settings":
        storage.settings_path(tmp_path).write_text('{"columns":4}', encoding="utf-8")
    profile = storage.profile_path(tmp_path)
    dictionary.write_project_profile(profile, AppSettings(columns=3), force=True)
    before = profile.read_bytes()
    native = dictionary.project_profile_preset_id
    observed = []

    def read(path, default):
        with pytest.raises(TimeoutError):
            with scope.configuration_directory_scope(path.parent, timeout=0):
                pytest.fail("profile fallback read outside the configuration lock")
        observed.append(path)
        return native(path, default)

    monkeypatch.setattr(dictionary, "project_profile_preset_id", read)
    ProjectState.open(tmp_path)
    assert observed == [profile]
    assert profile.read_bytes() == before
    with scope.configuration_directory_scope(tmp_path, timeout=0):
        pass


def test_route_switch_during_configuration_read_is_rejected(tmp_path, monkeypatch):
    path = storage.settings_path(tmp_path)
    AppSettings(columns=3).to_json(path)
    before = path.read_bytes()
    native = settings_model.read_project_settings_snapshot

    def read(cls, target):
        result = native(cls, target)
        # Simulate an out-of-band route publication, not a cooperating
        # migration (which already contends on the legacy directory lock).
        storage.ensure_project_storage(tmp_path, "test")
        return result

    monkeypatch.setattr(settings_model, "read_project_settings_snapshot", read)
    with pytest.raises(RuntimeError, match="configuration route changed"):
        ProjectState.open(tmp_path)
    assert path.read_bytes() == before


def test_empty_folder_does_not_create_configuration_lock(tmp_path):
    ProjectState.open(tmp_path)
    assert not (tmp_path / scope.CONFIG_LOCK_NAME).exists()
