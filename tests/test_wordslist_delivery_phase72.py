"""Reference wordlist worker: private containers and stale-path delivery."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import threading

import pytest

from picture_capture.ui import lexicon_compare_workflow as workflow


def fixture(tmp_path, *, existing=True):
    source = tmp_path / "words.txt"
    if existing:
        source.write_text("甲\n乙\n", encoding="utf-8")
    events = []
    jobs = []
    original = ["old"]
    settings = SimpleNamespace(wordslist_path="words.txt",
                               to_json=lambda path: events.append(("persist", path)))
    project = SimpleNamespace(root=tmp_path, words=original, settings=settings)
    view = SimpleNamespace(
        project=project, settings=settings, _project_words=set(original),
        current_page=tmp_path / "page.png", image=object(),
        status_var=SimpleNamespace(set=lambda message: events.append(("status", message))),
        redraw=lambda: events.append(("redraw", None)),
        show_error=lambda *args: events.append(("error", args)),
        _start_ui_worker=lambda key, worker, done, failed: jobs.append((key, worker, done, failed)),
    )
    deps = SimpleNamespace(
        resolve_wordslist_path=lambda root, configured: root / configured,
        read_noncomment_lines=lambda path: ["甲", "𠯩", "cafe\u0301", "甲"],
        settings_path=lambda root: root / "settings.json",
    )
    return view, deps, project, events, jobs


def test_worker_prepares_private_list_and_membership_before_tk_delivery(tmp_path):
    view, deps, project, events, jobs = fixture(tmp_path)
    owner_thread = threading.get_ident()
    visits = []

    class Source(list):
        def __iter__(self):
            visits.append(threading.get_ident())
            return super().__iter__()

    source = Source(["甲", "𠯩", "cafe\u0301", "甲"])
    deps.read_noncomment_lines = lambda path: source
    workflow._request_wordslist_reload(view, deps, persist=False,
                                     on_done=lambda path, count: events.append(("done", count)))
    key, worker, done, failed = jobs[0]
    assert key == "wordslist-reload"
    with ThreadPoolExecutor(max_workers=1) as pool:
        prepared = pool.submit(worker).result()
    assert visits and all(t != owner_thread for t in visits)
    assert project.words == ["old"] and view._project_words == {"old"}
    assert prepared[0] is not source
    done(prepared)
    assert project.words is prepared[0] and view._project_words is prepared[1]
    assert project.words == ["甲", "𠯩", "cafe\u0301", "甲"]
    assert view._project_words == {"甲", "𠯩", "cafe\u0301"}
    assert ("done", 4) in events and ("redraw", None) in events
    assert not any(kind == "persist" for kind, _ in events)


@pytest.mark.parametrize("selected", [False, True])
def test_changed_configured_path_disallows_stale_delivery(tmp_path, selected):
    view, deps, project, events, jobs = fixture(tmp_path)
    choice = tmp_path / "chosen.txt"
    choice.write_text("甲", encoding="utf-8")
    workflow._request_wordslist_reload(
        view, deps, choice if selected else None,
        on_done=lambda *_: pytest.fail("stale completion callback"),
        on_error=lambda *_: pytest.fail("stale error callback"),
    )
    _, worker, done, failed = jobs[0]
    prepared = worker()
    view.settings.wordslist_path = "newer.txt"
    done(prepared)
    failed(OSError("stale"), None)
    assert view.settings.wordslist_path == "newer.txt"
    assert project.words == ["old"] and view._project_words == {"old"}
    assert not any(kind in {"persist", "redraw", "error"} for kind, _ in events)
    assert "旧加载结果已丢弃" in events[-1][1]


def test_project_switch_discards_pending_success_and_failure(tmp_path):
    view, deps, old, events, jobs = fixture(tmp_path)
    workflow._request_wordslist_reload(view, deps)
    _, worker, done, failed = jobs[0]
    prepared = worker()
    view.project = SimpleNamespace(root=tmp_path, words=["new"], settings=view.settings)
    prior = list(events)
    done(prepared)
    failed(OSError("stale"), None)
    assert old.words == ["old"] and view.project.words == ["new"]
    assert events == prior


def test_selected_path_persist_and_redraw_keep_contract(tmp_path):
    view, deps, project, events, jobs = fixture(tmp_path)
    choice = tmp_path / "new.txt"
    choice.write_text("新", encoding="utf-8")
    workflow._request_wordslist_reload(view, deps, choice)
    _, worker, done, _ = jobs[0]
    assert view.settings.wordslist_path == "words.txt"
    done(worker())
    assert view.settings.wordslist_path == project.settings.wordslist_path == "new.txt"
    assert ("persist", tmp_path / "settings.json") in events
    assert ("redraw", None) in events


def test_missing_path_prepares_empty_containers(tmp_path):
    view, deps, project, events, jobs = fixture(tmp_path, existing=False)
    workflow._request_wordslist_reload(view, deps, persist=False, redraw=False)
    _, worker, done, _ = jobs[0]
    prepared = worker()
    assert prepared == ([], set())
    done(prepared)
    assert project.words == [] and view._project_words == set()
    assert not any(kind in {"persist", "redraw"} for kind, _ in events)


def test_current_worker_failure_retains_previous_list(tmp_path):
    view, deps, project, events, jobs = fixture(tmp_path)
    errors = []
    workflow._request_wordslist_reload(view, deps, on_error=errors.append)
    _, _, _, failed = jobs[0]
    error = OSError("read failure")
    failed(error, None)
    assert errors == [error]
    assert project.words == ["old"] and view._project_words == {"old"}
    assert not any(kind in {"persist", "redraw"} for kind, _ in events)


def test_explicit_selection_persists_proposal_before_live_adoption(tmp_path):
    from dataclasses import dataclass

    view, deps, project, events, jobs = fixture(tmp_path)
    target = tmp_path / "settings.json"
    choice = tmp_path / "chosen.txt"
    choice.write_text("新", encoding="utf-8")

    @dataclass
    class Settings:
        wordslist_path: str = "words.txt"
        def to_json(self, path):
            assert self is not view.settings
            assert view.settings.wordslist_path == project.settings.wordslist_path == "words.txt"
            assert project.words == ["old"] and view._project_words == {"old"}
            path.write_text(self.wordslist_path, encoding="utf-8")

    view.settings = project.settings = Settings()
    workflow._request_wordslist_reload(view, deps, choice)
    _, worker, done, _ = jobs[0]
    done(worker())
    assert target.read_text(encoding="utf-8") == "chosen.txt"
    assert view.settings.wordslist_path == project.settings.wordslist_path == "chosen.txt"
    assert project.words == ["甲", "𠯩", "cafe\u0301", "甲"]


@pytest.mark.parametrize("after_write", [False, True])
def test_failed_selection_preserves_live_state_and_fences_retry(tmp_path, after_write):
    from picture_capture.ui.settings.publication_guard import publication_warning

    view, deps, project, events, jobs = fixture(tmp_path)
    choice = tmp_path / "chosen.txt"
    choice.write_text("新", encoding="utf-8")
    target = tmp_path / "settings.json"
    target.write_text("original", encoding="utf-8")
    errors = []

    def fail(path):
        if after_write:
            path.write_text("possibly published", encoding="utf-8")
        raise OSError("injected writer failure")

    view.settings.to_json = fail
    workflow._request_wordslist_reload(view, deps, choice, on_error=errors.append)
    _, worker, done, _ = jobs[0]
    done(worker())
    assert len(errors) == 1 and "保存未确认" in str(errors[0])
    assert view.settings.wordslist_path == project.settings.wordslist_path == "words.txt"
    assert project.words == ["old"] and view._project_words == {"old"}
    assert target.read_text(encoding="utf-8") == ("possibly published" if after_write else "original")
    assert publication_warning(SimpleNamespace(parent=view))
    workflow._request_wordslist_reload(view, deps, choice, on_error=errors.append)
    assert len(jobs) == 1 and len(errors) == 2
    assert not any(kind == "redraw" for kind, _ in events)
    view.project = SimpleNamespace(root=tmp_path, words=["reloaded"], settings=view.settings)
    assert not publication_warning(SimpleNamespace(parent=view))


def test_fence_created_during_read_blocks_persisted_adoption(tmp_path):
    from picture_capture.ui.settings.publication_guard import mark_project_publication_uncertain

    view, deps, project, events, jobs = fixture(tmp_path)
    errors = []
    workflow._request_wordslist_reload(view, deps, on_error=errors.append)
    _, worker, done, _ = jobs[0]
    prepared = worker()
    mark_project_publication_uncertain(view, project, "prior write uncertain")
    done(prepared)
    assert len(errors) == 1 and "prior write uncertain" in str(errors[0])
    assert project.words == ["old"] and view._project_words == {"old"}
    assert not any(kind in {"persist", "redraw"} for kind, _ in events)


def test_read_only_reload_does_not_publish_under_fence(tmp_path):
    from picture_capture.ui.settings.publication_guard import mark_project_publication_uncertain

    view, deps, project, events, jobs = fixture(tmp_path)
    mark_project_publication_uncertain(view, project, "prior write uncertain")
    workflow._request_wordslist_reload(view, deps, persist=False, redraw=False)
    _, worker, done, _ = jobs[0]
    done(worker())
    assert project.words == ["甲", "𠯩", "cafe\u0301", "甲"]
    assert not any(kind in {"persist", "redraw"} for kind, _ in events)



@pytest.mark.parametrize("after_write", [False, True])
def test_sync_reference_failure_retains_live_state_and_fences_async(tmp_path, after_write):
    from picture_capture.ui.settings.publication_guard import project_publication_warning

    view, deps, project, events, jobs = fixture(tmp_path)
    choice = tmp_path / "chosen.txt"
    choice.write_text("新", encoding="utf-8")
    target = tmp_path / "settings.json"
    target.write_text("old", encoding="utf-8")

    def fail(path):
        if after_write:
            path.write_text("possibly published", encoding="utf-8")
        raise OSError("writer failure")

    view.settings.to_json = fail
    with pytest.raises(RuntimeError, match="保存未确认"):
        workflow.reload_wordslist_reference(view, deps, choice)
    assert view.settings.wordslist_path == project.settings.wordslist_path == "words.txt"
    assert project.words == ["old"] and view._project_words == {"old"}
    assert target.read_text(encoding="utf-8") == ("possibly published" if after_write else "old")
    assert project_publication_warning(view)
    errors = []
    workflow._request_wordslist_reload(view, deps, choice, on_error=errors.append)
    assert len(errors) == 1 and not jobs


def test_sync_read_error_leaves_live_path_and_disk_unmodified(tmp_path):
    view, deps, project, events, jobs = fixture(tmp_path)
    choice = tmp_path / "chosen.txt"
    choice.write_text("新", encoding="utf-8")

    def fail(path):
        raise OSError("reader failure")

    deps.read_noncomment_lines = fail
    with pytest.raises(OSError, match="reader failure"):
        workflow.reload_wordslist_reference(view, deps, choice)
    assert view.settings.wordslist_path == project.settings.wordslist_path == "words.txt"
    assert project.words == ["old"] and view._project_words == {"old"}
    assert not any(kind in {"persist", "redraw"} for kind, _ in events)


def test_sync_success_supersedes_same_path_worker(tmp_path):
    view, deps, project, events, jobs = fixture(tmp_path)
    workflow._request_wordslist_reload(view, deps, persist=False)
    view._invalidate_ui_worker = lambda key: events.append(("invalidate", key))
    path, count = workflow.reload_wordslist_reference(view, deps, persist=False)
    assert path == tmp_path / "words.txt" and count == 4
    assert ("invalidate", "wordslist-reload") in events
    assert project.words == ["甲", "𠯩", "cafe\u0301", "甲"]
    assert not any(kind == "persist" for kind, _ in events)



def test_sync_rejects_path_changed_during_read(tmp_path):
    view, deps, project, events, jobs = fixture(tmp_path)

    def read(path):
        view.settings.wordslist_path = "newer.txt"
        return ["stale"]

    deps.read_noncomment_lines = read
    with pytest.raises(RuntimeError, match="词表路径已变化"):
        workflow.reload_wordslist_reference(view, deps)
    assert view.settings.wordslist_path == "newer.txt"
    assert project.words == ["old"] and view._project_words == {"old"}
    assert not any(kind in {"persist", "redraw"} for kind, _ in events)


def test_sync_read_only_under_fence(tmp_path):
    from picture_capture.ui.settings.publication_guard import mark_project_publication_uncertain

    view, deps, project, events, jobs = fixture(tmp_path)
    mark_project_publication_uncertain(view, project, "prior write uncertain")
    with pytest.raises(RuntimeError, match="prior write uncertain"):
        workflow.reload_wordslist_reference(view, deps)
    assert project.words == ["old"]
    assert workflow.reload_wordslist_reference(view, deps, persist=False, redraw=False) == (
        tmp_path / "words.txt", 4,
    )
    assert project.words == ["甲", "𠯩", "cafe\u0301", "甲"]
    assert not any(kind in {"persist", "redraw"} for kind, _ in events)



def test_sync_reload_accepts_uninitialized_tk_shell(tmp_path):
    import tkinter as tk
    from picture_capture.ui.settings.publication_guard import project_publication_warning

    view, deps, project, events, jobs = fixture(tmp_path)

    class Shell(tk.Tk):
        def _invalidate_ui_worker(self, key):
            pytest.fail("worker runtime does not exist yet")

    shell = Shell.__new__(Shell)
    vars(shell).update(vars(view))
    assert not project_publication_warning(shell)
    assert workflow.reload_wordslist_reference(shell, deps, redraw=False) == (tmp_path / "words.txt", 4)
    assert ("persist", tmp_path / "settings.json") in events


def test_sync_reload_invalidates_initialized_class_worker(tmp_path):
    import tkinter as tk

    view, deps, project, events, jobs = fixture(tmp_path)

    class Shell(tk.Tk):
        def _invalidate_ui_worker(self, key):
            self._ui_worker_generations[key] += 1
            self._ui_worker_handlers.pop((key, 1))

    shell = Shell.__new__(Shell)
    vars(shell).update(vars(view))
    shell._ui_worker_generations = {"wordslist-reload": 1}
    shell._ui_worker_handlers = {("wordslist-reload", 1): object(), ("other", 1): object()}
    workflow.reload_wordslist_reference(shell, deps, persist=False, redraw=False)
    assert shell._ui_worker_generations == {"wordslist-reload": 2}
    assert set(shell._ui_worker_handlers) == {("other", 1)}
