"""No new-project bootstrap or migration over unresolved configuration intent."""
from pathlib import Path

import pytest

from picture_capture.persistence.configuration_scope import (
    CONFIG_LOCK_NAME, configuration_directory_scope, configuration_write_scope,
    require_clear_configuration_routes,
)
from picture_capture.persistence.project_storage import (
    migrate_legacy_project, storage_root, settings_path, profile_path,
)
from picture_capture.models import ProjectState


@pytest.mark.parametrize("managed_location", [False, True])
def test_pending_route_refuses_open_and_migration_without_touching_files(tmp_path, managed_location):
    directory = storage_root(tmp_path) if managed_location else tmp_path
    directory.mkdir(exist_ok=True)
    journal = directory / ".settings-profile-publish-test.pending.json"
    journal.write_bytes(b"retain recovery evidence")
    scan = tmp_path / "scan.png"
    scan.write_bytes(b"source scan")
    before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(RuntimeError, match="Unresolved Settings/Profile"):
        require_clear_configuration_routes(tmp_path)
    with pytest.raises(RuntimeError, match="Unresolved Settings/Profile"):
        ProjectState.open(tmp_path)
    with pytest.raises(RuntimeError, match="Unresolved Settings/Profile"):
        migrate_legacy_project(tmp_path, "test")
    assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_clear_preflight_does_not_create_nonproject_files(tmp_path):
    require_clear_configuration_routes(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_migration_holds_legacy_lock_and_rejects_stale_legacy_writer(tmp_path, monkeypatch):
    import picture_capture.persistence.project_storage as owner
    old_settings = tmp_path / "picture_capture_settings.json"
    old_profile = tmp_path / "dictionary_profile.json"
    old_settings.write_bytes(b'{"columns":2}')
    old_profile.write_bytes(b'{"format":"old"}')
    original_copy = owner.shutil.copy2
    seen = []
    def copy(source, destination, *args, **kwargs):
        if Path(source) == old_settings:
            with pytest.raises(TimeoutError):
                with configuration_directory_scope(tmp_path, timeout=0):
                    pytest.fail("migration did not hold the legacy lock")
            seen.append(True)
        return original_copy(source, destination, *args, **kwargs)
    monkeypatch.setattr(owner.shutil, "copy2", copy)
    report = migrate_legacy_project(tmp_path, "test")
    assert seen and report.files_copied == 2
    assert settings_path(tmp_path).read_bytes() == b'{"columns":2}'
    assert profile_path(tmp_path).read_bytes() == b'{"format":"old"}'
    assert not old_settings.exists() and not old_profile.exists()
    assert (tmp_path / CONFIG_LOCK_NAME).is_file()
    for stale in (old_settings, old_profile):
        with pytest.raises(RuntimeError, match="route changed"):
            with configuration_write_scope(stale):
                stale.write_bytes(b"stale")
        assert not stale.exists()
    with configuration_write_scope(profile_path(tmp_path)):
        assert profile_path(tmp_path).is_file()


def test_migration_contention_does_not_create_managed_route(tmp_path):
    old = tmp_path / "picture_capture_settings.json"
    old.write_bytes(b"original")
    with configuration_directory_scope(tmp_path):
        with pytest.raises(TimeoutError):
            migrate_legacy_project(tmp_path, "test")
    assert old.read_bytes() == b"original"
    assert not storage_root(tmp_path).exists()


def test_pending_legacy_marker_is_existing_project(tmp_path):
    from picture_capture.persistence.project_storage import has_legacy_project_data
    (tmp_path / ".settings-profile-publish-test.pending.json").write_bytes(b"pending")
    assert has_legacy_project_data(tmp_path)


def test_coordinated_pair_cannot_recreate_migrated_legacy_route(tmp_path):
    from picture_capture.persistence.profile_pair_publication import publish_profile_pair_coordinated
    old_settings = tmp_path / "picture_capture_settings.json"
    old_profile = tmp_path / "dictionary_profile.json"
    old_settings.write_bytes(b"old settings")
    old_profile.write_bytes(b"old profile")
    migrate_legacy_project(tmp_path, "test")
    with pytest.raises(RuntimeError, match="route changed"):
        publish_profile_pair_coordinated(tmp_path, old_settings.name,
                                         expected=(None, None), payloads=(b"stale", b"stale"))
    assert not old_settings.exists() and not old_profile.exists()
    assert settings_path(tmp_path).read_bytes() == b"old settings"
    assert profile_path(tmp_path).read_bytes() == b"old profile"
