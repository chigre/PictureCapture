"""Native Wizard saves must publish a verified pair before changing live values."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from picture_capture.models import AppSettings
from picture_capture.persistence import configuration_scope as scope
from picture_capture.persistence import file_publication as pub
from picture_capture.persistence import project_storage as storage
from picture_capture.profile import dictionary, setup, wizard_persistence as owner


def fixture(root, managed):
    if managed:
        storage.ensure_project_storage(root, "test")
    project = SimpleNamespace(root=root)
    settings = AppSettings(columns=2)
    target = storage.settings_path(root)
    sidecar = storage.profile_path(root)
    settings.to_json(target)
    dictionary.write_project_profile(sidecar, settings, force=True)
    calls = []
    parent = SimpleNamespace(project=project, settings=settings,
                             sync_quick_settings=lambda: calls.append("sync"),
                             redraw=lambda: calls.append("redraw"))
    w = SimpleNamespace(parent=parent, project=project, working=replace(settings),
                        _settings_from_ui=lambda: replace(settings, columns=3))
    return w, target, sidecar, calls


@pytest.mark.parametrize("managed", [False, True])
def test_native_wizard_commits_pair_before_refresh(tmp_path, managed):
    w, target, sidecar, calls = fixture(tmp_path, managed)
    before = sidecar.read_bytes()
    def sync():
        assert AppSettings.from_json(target).columns == 3
        assert sidecar.read_bytes() != before
        assert w.parent.settings.columns == 3
        calls.append("sync")
    w.parent.sync_quick_settings = sync
    setup.ProjectProfileWizard._persist_current_profile(w, apply_runtime=True)
    assert w.working.columns == 3
    assert calls == ["sync", "redraw"]
    assert not scope.configuration_journals(target.parent)


@pytest.mark.parametrize("managed", [False, True])
def test_native_wizard_second_file_failure_restores_both(tmp_path, monkeypatch, managed):
    w, target, sidecar, calls = fixture(tmp_path, managed)
    before = target.read_bytes(), sidecar.read_bytes()
    native = pub._replace_verified
    def replace_file(source, destination):
        if destination == sidecar and source.name.endswith(".tmp"):
            raise OSError("injected Profile publication failure")
        native(source, destination)
    monkeypatch.setattr(pub, "_replace_verified", replace_file)
    with pytest.raises(OSError, match="injected Profile"):
        setup.ProjectProfileWizard._persist_current_profile(w, apply_runtime=True)
    assert (target.read_bytes(), sidecar.read_bytes()) == before
    assert w.parent.settings.columns == w.working.columns == 2
    assert not calls
    assert not scope.configuration_journals(target.parent)


@pytest.mark.parametrize("managed", [False, True])
def test_native_wizard_busy_scope_keeps_disk_and_live_values(tmp_path, managed):
    w, target, sidecar, calls = fixture(tmp_path, managed)
    before = target.read_bytes(), sidecar.read_bytes()
    with scope.configuration_directory_scope(target.parent):
        with pytest.raises(TimeoutError, match="Settings/Profile is busy"):
            setup.ProjectProfileWizard._persist_current_profile(w)
    assert (target.read_bytes(), sidecar.read_bytes()) == before
    assert w.parent.settings.columns == w.working.columns == 2
    assert not calls


def test_confirm_dialog_cannot_reenter_close(tmp_path):
    calls = []
    w = SimpleNamespace(working=SimpleNamespace(profile_last_validated_pages=[]),
                        _closing=False, _validation_running=False,
                        _save_profile_progress=lambda **kw: calls.append(kw["finalize"]) or True,
                        destroy=lambda: calls.append("destroy"))
    def ask(*args, **kwargs):
        owner.save_and_close(w, deps=deps)
        owner.close_without_save(w, deps=deps)
        return True
    deps = {"messagebox": SimpleNamespace(askyesno=ask), "PROFILE_SETUP_VERSION": 1}
    owner.save_and_close(w, deps=deps)
    assert calls == [False, True, "destroy"]
    assert not vars(w).get("_profile_close_in_progress")
