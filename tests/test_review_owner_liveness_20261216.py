"""Unknown ReviewWindow liveness is not evidence of a destroyed editor."""
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk

import pytest

from picture_capture.ui import main_dialog_lifecycle, main_entry_actions
from picture_capture.ui import project_session_workflow, project_switch_guard


@pytest.mark.parametrize("stage", ["exists", "lift", "focus_force"])
@pytest.mark.parametrize("error", [tk.TclError, RuntimeError, AttributeError])
def test_reopen_preserves_unavailable_review(stage, error):
    def fail():
        raise error("private path")

    review = SimpleNamespace(winfo_exists=lambda: True, lift=lambda: None,
                             focus_force=lambda: None)
    setattr(review, "winfo_exists" if stage == "exists" else stage, fail)
    notes = []
    app = SimpleNamespace(review_window=review, guard=lambda: True, entries=[object()],
                          status_var=SimpleNamespace(set=notes.append),
                          _sync_entry_editor_texts=lambda: pytest.fail("must not sync old preview"))
    main_dialog_lifecycle.open_review(app, deps={"tk": tk,
        "ReviewWindow": lambda *_: pytest.fail("must not create another review")})
    assert app.review_window is review
    assert "状态暂不可确认" in notes[-1] and "private" not in notes[-1]


def test_reopen_replaces_explicitly_destroyed_review():
    old = SimpleNamespace(winfo_exists=lambda: False)
    replacement, calls = object(), []
    app = SimpleNamespace(review_window=old, guard=lambda: True, entries=[object()],
                          settings=SimpleNamespace(), _sync_entry_editor_texts=lambda: calls.append("sync"),
                          redraw=lambda: calls.append("redraw"))
    main_dialog_lifecycle.open_review(app, deps={"tk": tk, "ReviewWindow": lambda _: replacement})
    assert app.review_window is replacement and calls == ["sync", "redraw"]


@pytest.mark.parametrize("error", [tk.TclError, RuntimeError, AttributeError])
def test_main_focusout_keeps_model_and_both_buffers_when_review_unavailable(error):
    def fail():
        raise error("private path")

    row = SimpleNamespace(word="original", confidence=0.8, manually_selected=False,
                          candidate_id=None)
    review = SimpleNamespace(winfo_exists=fail, vars=[SimpleNamespace(get=lambda: "review edit")])
    widget = SimpleNamespace(get=lambda: "main edit")
    notes = []
    app = SimpleNamespace(review_window=review, _claim_page_for_manual_edit=lambda: True,
                          status_var=SimpleNamespace(set=notes.append), _style_entry_editor=lambda *a: None)
    main_entry_actions.update_entry(app, SimpleNamespace(tk=tk), row, widget)
    assert row.word == "original" and row.confidence == 0.8 and not row.manually_selected
    assert app.review_window is review and review.vars[0].get() == "review edit"
    assert widget.get() == "main edit"
    assert "文字仍保留" in notes[-1] and "private" not in notes[-1]


@pytest.mark.parametrize("error", [tk.TclError, RuntimeError, AttributeError])
@pytest.mark.parametrize("stage", [0, 1, 2])
def test_project_precommit_refuses_unknown_review_at_every_boundary(error, stage):
    events, notes, checks = [], [], []
    def exists():
        checks.append(True)
        if len(checks) == stage + 1:
            raise error("private path")
        return False
    project = object()
    review = SimpleNamespace(winfo_exists=exists)
    app = SimpleNamespace(project=project, review_window=review, _batch_active=False,
                          _ui_worker_key_active=lambda _: False, status_var=SimpleNamespace(set=notes.append))
    assert not project_switch_guard.prepare_project_switch(app, project,
        save_previous=lambda: events.append("save"), sources_current=lambda: events.append("observe") or True)
    assert events == ["save", "observe"][:stage]
    assert app.project is project and app.review_window is review
    assert "状态暂不可确认" in notes[-1] and "private" not in notes[-1]


@pytest.mark.parametrize("error", [tk.TclError, RuntimeError, AttributeError])
def test_project_load_preflight_does_not_start_when_review_unknown(tmp_path, error):
    def fail():
        raise error("private path")
    notes = []
    project = SimpleNamespace(root=tmp_path / "old")
    review = SimpleNamespace(winfo_exists=fail)
    app = SimpleNamespace(project=project, current_page=None, review_window=review,
                          _batch_active=False, _ui_worker_key_active=lambda _: False,
                          _preprocess_mode_active=lambda: False, status_var=SimpleNamespace(set=notes.append),
                          _flush_deferred_page_save=lambda: pytest.fail("must not start project switch"))
    names = ("messagebox", "Image", "json", "ProjectState", "STORAGE_DIRNAME", "_project_templates",
             "has_legacy_project_data", "is_managed_project", "migrate_legacy_project", "settings_path",
             "ocr_cache_root", "pdic_path", "ppp_read_path_for_image", "read_page_sections", "read_pdic",
             "read_ppp", "normalize_page_rgb", "themed_display_image")
    deps = SimpleNamespace(Path=Path, tk=tk, **{name: None for name in names})
    project_session_workflow._load_project(app, deps, tmp_path / "new")
    assert app.project is project and app.review_window is review
    assert "状态暂不可确认" in notes[-1] and "private" not in notes[-1]


@pytest.mark.parametrize("ocr_visible", [False, True])
def test_open_review_rebuilds_main_canvas_only_if_ocr_aids_changed(ocr_visible):
    events = []
    review = object()
    app = SimpleNamespace(
        review_window=None, guard=lambda: True, entries=[object()],
        settings=SimpleNamespace(review_main_show_ocr_choices=ocr_visible),
        _sync_entry_editor_texts=lambda: events.append("sync"),
        redraw=lambda: events.append("redraw"),
    )
    main_dialog_lifecycle.open_review(app, deps={"tk": tk, "ReviewWindow": lambda _: review})
    assert app.review_window is review
    assert app.settings.review_main_show_ocr_choices is False
    assert events == (["sync", "redraw"] if ocr_visible else ["sync"])
