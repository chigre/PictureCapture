"""Migration cleanup must never remove unverified or newly created legacy data."""
from pathlib import Path

import pytest

from picture_capture.persistence import project_storage as owner


def _legacy(root):
    settings = root / "picture_capture_settings.json"
    page = root / "page.pdic"
    nested = root / "QT" / "PSW" / "entry.txt"
    nested.parent.mkdir(parents=True)
    settings.write_bytes(b'{"columns":2}')
    page.write_bytes(b"old page")
    nested.write_bytes(b"old word")
    return settings, page, nested


def test_silent_directory_rename_cannot_delete_legacy_sources(tmp_path, monkeypatch):
    originals = _legacy(tmp_path)
    before = [p.read_bytes() for p in originals]
    native = Path.rename
    def rename(source, target):
        if source.name == "." + owner.STORAGE_DIRNAME + ".migrating":
            return Path(target)
        return native(source, target)
    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises((RuntimeError, OSError)):
        owner.migrate_legacy_project(tmp_path, "test")
    assert [p.read_bytes() for p in originals] == before
    assert not owner.storage_root(tmp_path).exists()


@pytest.mark.parametrize("fault", ["changed_source", "changed_destination", "new_file", "new_dir"])
def test_changes_after_publish_are_not_deleted(tmp_path, monkeypatch, fault):
    settings, page, nested = _legacy(tmp_path)
    native = Path.rename
    extra = nested.parent / "new.txt"
    extra_dir = nested.parent / "new-empty-directory"
    def rename(source, target):
        result = native(source, target)
        if source.name == "." + owner.STORAGE_DIRNAME + ".migrating":
            if fault == "changed_source":
                nested.write_bytes(b"updated legacy word")
            elif fault == "changed_destination":
                (Path(target) / "QT" / "PSW" / "entry.txt").write_bytes(b"changed copy")
            elif fault == "new_file":
                extra.write_bytes(b"new legacy file")
            else:
                extra_dir.mkdir()
        return result
    monkeypatch.setattr(Path, "rename", rename)
    report = owner.migrate_legacy_project(tmp_path, "test")
    assert report.warnings
    assert owner.settings_path(tmp_path).read_bytes() == b'{"columns":2}'
    assert not settings.exists() and not page.exists()
    if fault == "changed_source":
        assert nested.read_bytes() == b"updated legacy word"
    elif fault == "changed_destination":
        assert nested.read_bytes() == b"old word"
    elif fault == "new_file":
        assert extra.read_bytes() == b"new legacy file"
    else:
        assert extra_dir.is_dir()


def test_clean_migration_removes_verified_sources_and_empty_directories(tmp_path):
    settings, page, nested = _legacy(tmp_path)
    report = owner.migrate_legacy_project(tmp_path, "test")
    assert not settings.exists() and not page.exists() and not (tmp_path / "QT").exists()
    assert (owner.storage_root(tmp_path) / "QT" / "PSW" / nested.name).read_bytes() == b"old word"
    assert report.files_copied == 3 and report.files_removed == 2
    assert report.directories_removed == 1 and not report.warnings
