"""Reentrant saves and readiness failures must not transfer ownership."""
from types import SimpleNamespace
from tkinter import TclError

import pytest

from picture_capture.ui.project_switch_guard import prepare_project_switch


@pytest.fixture
def scene():
    old = object()
    messages, events = [], []
    app = SimpleNamespace(project=old, _batch_active=False,
                          _ui_worker_key_active=lambda _: False, review_window=None,
                          status_var=SimpleNamespace(set=messages.append),
                          current_index=3, entries=['human edit'])
    return app, old, messages, events


@pytest.mark.parametrize('stage', ['save', 'observe'])
@pytest.mark.parametrize('change', ['project', 'batch', 'profile', 'review'])
def test_reentrant_change_refuses(scene, stage, change):
    app, old, messages, events = scene
    def mutate():
        if change == 'project':
            app.project = object()
        elif change == 'batch':
            app._batch_active = True
        elif change == 'profile':
            app._ui_worker_key_active = lambda _: True
        else:
            app.review_window = SimpleNamespace(winfo_exists=lambda: True)
    def save():
        events.append('save')
        if stage == 'save':
            mutate()
    def observe():
        events.append('observe')
        if stage == 'observe':
            mutate()
        return True
    assert prepare_project_switch(app, old, save_previous=save, sources_current=observe) is False
    assert events == (['save'] if stage == 'save' else ['save', 'observe'])
    assert messages and app.current_index == 3 and app.entries == ['human edit']
    assert (app.project is old) == (change != 'project')


@pytest.mark.parametrize('error', [OSError, RuntimeError, ValueError, TclError])
def test_observation_exception_refuses_without_leaking_details(scene, error):
    app, old, messages, events = scene
    def observe():
        raise error('private path')
    assert prepare_project_switch(app, old, save_previous=lambda: None, sources_current=observe) is False
    assert app.project is old and 'private path' not in messages[-1]


def test_explicit_save_refusal_never_observes_target(scene):
    app, old, messages, events = scene
    assert prepare_project_switch(app, old, save_previous=lambda: False,
                                  sources_current=lambda: events.append('observe')) is False
    assert events == [] and app.project is old and messages


def test_success_preserves_old_state_until_caller_commits(scene):
    app, old, messages, events = scene
    assert prepare_project_switch(app, old, save_previous=lambda: None, sources_current=lambda: True)
    assert app.project is old and app.entries == ['human edit'] and messages == []


@pytest.mark.parametrize('fault', ['unchanged', 'pending', 'unrecoverable', 'changed', 'missing', 'late-marker'])
def test_prepared_page_readiness(fault):
    from picture_capture.ui.project_switch_guard import verify_project_page_ready
    events = []
    def marker():
        events.append('marker')
        return fault in ('pending', 'unrecoverable') or (fault == 'late-marker' and events.count('marker') == 2)
    def recover():
        events.append('recover')
        return fault != 'unrecoverable'
    def observe():
        events.append('observe')
        return 'changed' if fault == 'changed' else 'stamp'
    assert verify_project_page_ready(expected=None if fault == 'missing' else 'stamp',
                                     observe_sources=observe, marker_present=marker,
                                     recover_pending=recover) is (fault == 'unchanged')
    if fault in ('pending', 'unrecoverable'):
        assert events == ['marker', 'recover']
    elif fault == 'missing':
        assert events == ['marker']
    elif fault == 'changed':
        assert events == ['marker', 'observe']
    else:
        assert events == ['marker', 'observe', 'marker']
