"""Project switch pre-commit refusal must not replace the previous session."""
from types import SimpleNamespace
from tkinter import TclError

import pytest

from picture_capture.ui.project_switch_guard import prepare_project_switch


@pytest.mark.parametrize("fault", [
    "project", "batch", "profile", "review", OSError, RuntimeError, ValueError,
    TclError, "changed", "ok", "destroyed",
])
def test_prepared_project_switch_gate_preserves_session(fault):
    old = object()
    events, messages = [], []
    app = SimpleNamespace(
        project=old, _batch_active=False,
        _ui_worker_key_active=lambda _: False, review_window=None,
        status_var=SimpleNamespace(set=messages.append),
        _page_meta_job="old-scan", _page_meta_generation=8,
        entries=["human edit"], current_index=3,
    )
    if fault == "project":
        app.project = object()
    if fault == "batch":
        app._batch_active = True
    if fault == "profile":
        app._ui_worker_key_active = lambda _: True
    if fault == "review":
        app.review_window = SimpleNamespace(winfo_exists=lambda: True)
    if fault == "destroyed":
        app.review_window = SimpleNamespace(winfo_exists=lambda: False)

    def save():
        events.append("save")
        if isinstance(fault, type):
            raise fault("private path")

    def current():
        events.append("observe")
        return fault != "changed"

    before = app.project
    accepted = fault in ("ok", "destroyed")
    assert prepare_project_switch(app, old, save_previous=save, sources_current=current) is accepted
    assert app.project is before
    assert app._page_meta_job == "old-scan" and app._page_meta_generation == 8
    assert app.entries == ["human edit"] and app.current_index == 3
    assert bool(messages) is not accepted
    assert all("private path" not in msg for msg in messages)
    expected = [] if fault in ("project", "batch", "profile", "review") else (
        ["save"] if isinstance(fault, type) else ["save", "observe"]
    )
    assert events == expected


@pytest.mark.parametrize("attribute", ["_settings_dialog", "_project_profile_wizard"])
@pytest.mark.parametrize("opened_during_save", [False, True])
def test_project_switch_refuses_live_parameter_editor(attribute, opened_during_save):
    old = object()
    messages, events = [], []
    app = SimpleNamespace(project=old, _batch_active=False,
                          _ui_worker_key_active=lambda _: False, review_window=None,
                          status_var=SimpleNamespace(set=messages.append))
    live = SimpleNamespace(winfo_exists=lambda: True)
    if not opened_during_save:
        setattr(app, attribute, live)
    def save():
        events.append("save")
        setattr(app, attribute, live)
    assert not prepare_project_switch(app, old, save_previous=save,
                                      sources_current=lambda: events.append("observe") or True)
    assert app.project is old
    assert events == (["save"] if opened_during_save else [])
    assert messages
