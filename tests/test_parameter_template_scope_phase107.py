"""Parameter reuse must not import source-volume evidence or interrupted settings."""
import json
from types import SimpleNamespace

import pytest

from picture_capture.models import AppSettings
from picture_capture.persistence import configuration_scope as scope
from picture_capture.persistence import project_storage as storage
from picture_capture.project import parameter_templates as owner


@pytest.mark.parametrize("managed", [False, True])
def test_source_validation_and_review_range_are_not_reused(tmp_path, managed):
    source, target = tmp_path / "old", tmp_path / "new"
    source.mkdir()
    target.mkdir()
    if managed:
        storage.ensure_project_storage(source, "test")
    settings = AppSettings(columns=3, focused_review_page_range="1-5",
                           profile_setup_version=9, profile_last_validated_pages=["old.png"])
    settings.to_json(storage.settings_path(source))
    snapshot = owner.load_parameters(source)
    for key in ("focused_review_page_range", "profile_setup_version", "profile_last_validated_pages"):
        assert key not in snapshot["settings"]
    project = SimpleNamespace(root=target, settings=AppSettings())
    assert owner.apply_parameters_to_project(project, source)
    saved = AppSettings.from_json(storage.settings_path(target))
    assert saved.columns == 3
    assert saved.focused_review_page_range == ""
    assert saved.profile_setup_version == 0
    assert saved.profile_last_validated_pages == []


def test_old_template_cannot_import_page_specific_crop_or_validation(tmp_path):
    target = tmp_path / "new"
    target.mkdir()
    template = tmp_path / "default.json"
    template.write_text(json.dumps({
        "format": owner.TEMPLATE_FORMAT, "version": owner.TEMPLATE_VERSION,
        "settings": {"columns": 4, "focused_review_page_range": "8-9",
                     "profile_setup_version": 99, "profile_last_validated_pages": ["old.jpg"]},
        "crop_settings": {"parallel_workers": 3, "special_pages": {"old": {}},
                          "page_overrides": {"old": {}}},
    }), encoding="utf-8")
    crop_path = storage.crop_settings_path(target, owner.CROP_FILENAME)
    crop_path.parent.mkdir(parents=True, exist_ok=True)
    crop_path.write_text(json.dumps({"special_pages": {"new": {"top_y": 2}},
                                     "page_overrides": {"new": {"bottom_y": 4}}}), encoding="utf-8")
    project = SimpleNamespace(root=target, settings=AppSettings())
    assert owner.apply_parameters_to_project(project, default_path=template)
    assert project.settings.columns == 4 and project.settings.profile_setup_version == 0
    assert project.settings.profile_last_validated_pages == []
    assert project.settings.focused_review_page_range == ""
    saved = json.loads(crop_path.read_text(encoding="utf-8"))
    assert saved == {"parallel_workers": 3, "special_pages": {"new": {"top_y": 2}},
                     "page_overrides": {"new": {"bottom_y": 4}}}


@pytest.mark.parametrize("managed", [False, True])
def test_source_pending_marker_blocks_copy_before_target_mutation(tmp_path, managed):
    source, target = tmp_path / "old", tmp_path / "new"
    source.mkdir()
    target.mkdir()
    if managed:
        storage.ensure_project_storage(source, "test")
    AppSettings(columns=3).to_json(storage.settings_path(source))
    marker = storage.settings_path(source).parent / ".settings-profile-publish-test.pending.json"
    marker.write_bytes(b"preserve")
    project = SimpleNamespace(root=target, settings=AppSettings(columns=2))
    with pytest.raises(RuntimeError, match="Unresolved Settings/Profile"):
        owner.apply_parameters_to_project(project, source)
    assert project.settings.columns == 2 and not list(target.iterdir())
    assert marker.read_bytes() == b"preserve"


@pytest.mark.parametrize("managed", [False, True])
def test_source_settings_writer_lock_blocks_copy(tmp_path, managed):
    if managed:
        storage.ensure_project_storage(tmp_path, "test")
    path = storage.settings_path(tmp_path)
    AppSettings(columns=3).to_json(path)
    with scope.configuration_directory_scope(path.parent):
        with pytest.raises(TimeoutError, match="Settings/Profile is busy"):
            owner.load_parameters(tmp_path)


def test_route_change_during_source_read_rejects_snapshot(tmp_path, monkeypatch):
    AppSettings(columns=3).to_json(storage.settings_path(tmp_path))
    native = AppSettings.from_json
    def read(path):
        result = native(path)
        storage.ensure_project_storage(tmp_path, "test")
        return result
    monkeypatch.setattr(AppSettings, "from_json", staticmethod(read))
    with pytest.raises(RuntimeError, match="route changed"):
        owner.load_parameters(tmp_path)
