"""Actual thumbnail preferences only adopt a confirmed live file publication."""
from types import SimpleNamespace

import pytest

from picture_capture.models import AppSettings
from picture_capture.ui import page_thumbnails as owner
from picture_capture.ui.settings.publication_guard import project_publication_warning


def _fixture(tmp_path, monkeypatch):
    destination = tmp_path / "settings.json"
    settings = AppSettings(page_list_thumbnail_size=80)
    settings.to_json(destination)
    messages = []
    project = SimpleNamespace(root=tmp_path)
    app = SimpleNamespace(project=project, settings=settings,
                          status_var=SimpleNamespace(set=messages.append))
    controller = SimpleNamespace(app=app)
    monkeypatch.setattr(owner, "settings_path", lambda root: destination)
    return controller, destination, messages


def test_thumbnail_noop_final_rename_does_not_adopt_preference(tmp_path, monkeypatch):
    controller, destination, messages = _fixture(tmp_path, monkeypatch)
    before = destination.read_bytes()
    native = owner.os.replace
    def replace(source, target):
        if owner.Path(target) == destination:
            return
        native(source, target)
    monkeypatch.setattr(owner.os, "replace", replace)
    assert not owner.PageThumbnailController._save(controller, "page_list_thumbnail_size", 120)
    assert controller.app.settings.page_list_thumbnail_size == 80
    assert destination.read_bytes() == before
    assert project_publication_warning(controller.app)
    assert messages and not list(tmp_path.glob(".thumbnail-settings-*"))


def test_thumbnail_pending_journal_never_stages_or_overwrites(tmp_path, monkeypatch):
    controller, destination, _ = _fixture(tmp_path, monkeypatch)
    before = destination.read_bytes()
    journal = tmp_path / ".settings-profile-publish-unresolved.pending.json"
    journal.write_bytes(b"keep")
    def forbidden(*args, **kwargs):
        pytest.fail("unresolved transaction must prevent thumbnail staging")
    monkeypatch.setattr(owner.tempfile, "mkstemp", forbidden)
    assert not owner.PageThumbnailController._save(controller, "page_list_thumbnail_size", 120)
    assert controller.app.settings.page_list_thumbnail_size == 80
    assert destination.read_bytes() == before and journal.read_bytes() == b"keep"


def test_thumbnail_route_change_during_staging_rejects_stale_target(tmp_path, monkeypatch):
    controller, destination, _ = _fixture(tmp_path, monkeypatch)
    before = destination.read_bytes()
    new_route = tmp_path / "other" / "settings.json"
    native = AppSettings.to_json
    def stage(settings, path):
        native(settings, path)
        monkeypatch.setattr(owner, "settings_path", lambda root: new_route)
    monkeypatch.setattr(AppSettings, "to_json", stage)
    assert not owner.PageThumbnailController._save(controller, "page_list_thumbnail_size", 120)
    assert controller.app.settings.page_list_thumbnail_size == 80
    assert destination.read_bytes() == before and not new_route.exists()
    assert not list(tmp_path.glob(".thumbnail-settings-*"))


def test_thumbnail_success_adopts_verified_preference(tmp_path, monkeypatch):
    controller, destination, _ = _fixture(tmp_path, monkeypatch)
    assert owner.PageThumbnailController._save(controller, "page_list_thumbnail_size", 120)
    assert controller.app.settings.page_list_thumbnail_size == 120
    assert AppSettings.from_json(destination).page_list_thumbnail_size == 120
    assert not project_publication_warning(controller.app)
