"""Invalid, unpublished Wizard fields must not trap a modal window."""
from dataclasses import dataclass, replace
from threading import Event
from types import SimpleNamespace

import pytest

from picture_capture.profile import wizard_persistence as owner


@dataclass
class Settings:
    columns: int = 2
    profile_setup_version: int = 0
    profile_last_validated_pages: tuple = ()
    dictionary_profile_id: str = "custom"

    def to_json(self, path):
        path.write_text(str(self.columns), encoding="utf-8")


def fixture(root, *, fault=None, answer=True, running=False):
    settings_path, profile_path = root / "settings.json", root / "dictionary_profile.json"
    settings_path.write_bytes(b"2")
    profile_path.write_bytes(b"old profile")
    project = SimpleNamespace(root=root)
    messages, calls, prompts = [], [], []
    status = SimpleNamespace(set=messages.append)
    parent = SimpleNamespace(project=project, settings=Settings(), status_var=status,
                             sync_quick_settings=lambda: calls.append("sync"),
                             redraw=lambda: calls.append("redraw"))
    def assemble():
        calls.append("assemble")
        if fault == "input":
            raise ValueError("invalid columns")
        return Settings(columns=3)
    def copy(dst, src):
        calls.append("copy")
        vars(dst).update(vars(src))
    def write(path, *args, **kwargs):
        calls.append("profile")
        if fault == "disk":
            raise OSError("injected write error")
        path.write_bytes(b"new profile")
    deps = dict(replace=replace, copy_settings=copy, settings_path=lambda _: settings_path,
                project_profile_path=lambda _: profile_path, write_project_profile=write)
    wizard = SimpleNamespace(parent=parent, project=project, working=Settings(),
                             new_project=False, _settings_from_ui=assemble,
                             _validation_running=running, _validation_stop_event=Event(),
                             _closing=False, validation_status_var=status,
                             destroy=lambda: calls.append("destroy"))
    def ask(*args, **kwargs):
        prompts.append((args, kwargs))
        if fault == "reentrant":
            owner.close_without_save(wizard, deps=close_deps)
            owner.save_and_close(wizard, deps=close_deps)
        return answer
    dialogs = SimpleNamespace(askyesno=ask, showerror=lambda *a, **k: messages.append(a))
    close_deps = dict(messagebox=dialogs, PROFILE_SETUP_VERSION=1)
    wizard._persist_current_profile = lambda **kw: owner.persist_current_profile(wizard, deps=deps, **kw)
    wizard._save_profile_progress = lambda **kw: owner.save_profile_progress(wizard, deps=close_deps, **kw)
    if fault == "switched":
        parent.project = SimpleNamespace(root=root / "different")
    return wizard, close_deps, calls, prompts, settings_path, profile_path


@pytest.mark.parametrize("fault", ["input", "switched"])
@pytest.mark.parametrize("answer", [True, False])
def test_prepublication_rejection_can_discard_only_after_confirmation(tmp_path, fault, answer):
    w, deps, calls, prompts, settings, profile = fixture(tmp_path, fault=fault, answer=answer)
    owner.close_without_save(w, deps=deps)
    assert ("destroy" in calls) is answer
    assert len(prompts) == 1 and prompts[0][1]["default"] == "no"
    assert "copy" not in calls and "profile" not in calls
    assert settings.read_bytes() == b"2" and profile.read_bytes() == b"old profile"
    assert w.parent.settings.columns == 2


def test_discard_requests_cooperative_validation_stop(tmp_path):
    w, deps, calls, prompts, *_ = fixture(tmp_path, fault="input", running=True)
    owner.close_without_save(w, deps=deps)
    assert w._closing and w._validation_close_requested and w._validation_stop_event.is_set()
    assert "destroy" not in calls
    owner.close_without_save(w, deps=deps)
    assert len(prompts) == 1 and calls.count("assemble") == 1


def test_disk_failure_never_offers_discard_as_safe(tmp_path):
    w, deps, calls, prompts, settings, profile = fixture(tmp_path, fault="disk")
    w._profile_draft_rejected = True  # previous failure cannot leak into this attempt
    owner.close_without_save(w, deps=deps)
    assert not w._closing and not prompts and "destroy" not in calls
    assert not w._profile_draft_rejected
    assert settings.read_bytes() == b"3" and profile.read_bytes() == b"old profile"


def test_normal_close_keeps_existing_persistence(tmp_path):
    w, deps, calls, prompts, settings, profile = fixture(tmp_path)
    owner.close_without_save(w, deps=deps)
    assert calls == ["assemble", "copy", "profile", "sync", "redraw", "destroy"]
    assert not prompts and settings.read_bytes() == b"3" and profile.read_bytes() == b"new profile"


def test_modal_confirmation_cannot_reenter_close_or_confirm(tmp_path):
    w, deps, calls, prompts, *_ = fixture(tmp_path, fault="reentrant")
    w.new_project = True
    owner.close_without_save(w, deps=deps)
    assert calls.count("assemble") == calls.count("destroy") == len(prompts) == 1
    assert not vars(w).get("_profile_close_in_progress")


def test_earlier_uncertain_publication_is_not_erased_by_validation_rejection(tmp_path):
    w, deps, calls, prompts, settings, profile = fixture(tmp_path, fault="disk")
    owner.close_without_save(w, deps=deps)
    assert w._profile_publication_uncertain

    def invalid():
        raise ValueError("new invalid input")
    w._settings_from_ui = invalid
    owner.close_without_save(w, deps=deps)
    assert w._profile_draft_rejected and w._profile_publication_uncertain
    assert not prompts and "destroy" not in calls
    assert settings.read_bytes() == b"3" and profile.read_bytes() == b"old profile"
