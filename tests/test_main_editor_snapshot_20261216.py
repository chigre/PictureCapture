"""Main editor collection is staged and failed publication remains retryable."""
from types import SimpleNamespace
import tkinter as tk

import pytest

from picture_capture.ui.main_pdic_persistence import _sync_entry_editor_texts
from picture_capture.proofreading.save_safety import protect_app_pdic_commit
from picture_capture.io.formats import pdic_path


class Editor:
    def __init__(self, text, *, exists=True, error=None):
        self.text = text
        self.exists = exists
        self.error = error

    def winfo_exists(self):
        return self.exists

    def get(self):
        if self.error:
            raise self.error("private path")
        return self.text

    def delete(self, *_):
        self.text = ""

    def insert(self, _, text):
        self.text = text


def sync(app):
    _sync_entry_editor_texts(app, deps={"tk": tk})


def case(tmp_path, bindings):
    a, b = SimpleNamespace(word="甲"), SimpleNamespace(word="乙")
    app = SimpleNamespace(current_page=tmp_path / "001.png", entries=[a, b],
                          entry_editor_bindings=bindings(a, b))
    pdic_path(app.current_page).write_bytes(b"before")
    return app, a, b


@pytest.mark.parametrize("error", [tk.TclError, RuntimeError, ValueError])
@pytest.mark.parametrize("guarded", [False, True])
def test_unreadable_live_editor_does_not_partially_update_and_can_retry(tmp_path, error, guarded):
    first, second = Editor("新甲"), Editor("新乙", error=error)
    app, a, b = case(tmp_path, lambda a, b: [(first, a), (second, b)])
    with pytest.raises(RuntimeError, match="暂不可读取"):
        if guarded:
            with protect_app_pdic_commit(app):
                sync(app)
        else:
            sync(app)
    assert (a.word, b.word) == ("甲", "乙")
    assert not getattr(app, "_deferred_save_uncertain", False)
    second.error = None
    with protect_app_pdic_commit(app):
        sync(app)
    assert (a.word, b.word) == ("新甲", "新乙")


@pytest.mark.parametrize("reverse", [False, True])
def test_clean_duplicate_cannot_overwrite_human_edit(tmp_path, reverse):
    old, new = Editor("甲"), Editor("新甲")
    app, a, b = case(tmp_path, lambda a, b: [(old, a), (new, a)][::(-1 if reverse else 1)])
    sync(app)
    assert a.word == "新甲"
    assert b.word == "乙"


def test_conflicting_duplicate_does_not_change_other_rows(tmp_path):
    app, a, b = case(tmp_path, lambda a, b: [(Editor("新乙"), b), (Editor("一"), a), (Editor("二"), a)])
    with pytest.raises(RuntimeError, match="不同人工输入"):
        with protect_app_pdic_commit(app):
            sync(app)
    assert (a.word, b.word) == ("甲", "乙")
    assert not getattr(app, "_deferred_save_uncertain", False)


@pytest.mark.parametrize("inactive", [False, True])
def test_stale_binding_does_not_prevent_verified_rollback(tmp_path, inactive):
    live = Editor("新甲")
    stale = Editor("旧", exists=inactive, error=tk.TclError)
    app, a, b = case(tmp_path, lambda a, b: [(live, a), (stale, SimpleNamespace(word="旧") if inactive else a)])
    with pytest.raises(OSError, match="disk full"):
        with protect_app_pdic_commit(app):
            sync(app)
            assert a.word == "新甲"
            raise OSError("disk full")
    assert a.word == "甲" and live.get() == "新甲"
    assert not getattr(app, "_deferred_save_uncertain", False)


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("published", [False, True])
def test_interrupt_before_or_after_write_uses_same_recovery_rules(tmp_path, error, published):
    app, a, b = case(tmp_path, lambda a, b: [(Editor("新甲"), a)])
    disk = pdic_path(app.current_page)
    with pytest.raises(error):
        with protect_app_pdic_commit(app):
            sync(app)
            if published:
                disk.write_bytes(b"after")
            raise error("interrupted")
    assert a.word == ("新甲" if published else "甲")
    assert disk.read_bytes() == (b"after" if published else b"before")
    assert bool(getattr(app, "_deferred_save_uncertain", False)) is published


def test_newer_input_is_preserved_when_model_has_not_changed(tmp_path):
    editor = Editor("甲")
    app, a, b = case(tmp_path, lambda a, b: [(editor, a)])
    with pytest.raises(OSError):
        with protect_app_pdic_commit(app):
            editor.text = "最新人工输入"
            raise OSError("disk full")
    assert a.word == "甲" and editor.get() == "最新人工输入"
    assert not getattr(app, "_deferred_save_uncertain", False)


def test_newer_input_with_speculative_model_change_remains_quarantined(tmp_path):
    editor = Editor("新甲")
    app, a, b = case(tmp_path, lambda a, b: [(editor, a)])
    with pytest.raises(OSError):
        with protect_app_pdic_commit(app):
            sync(app)
            editor.text = "最新人工输入"
            raise OSError("disk full")
    assert a.word == "新甲" and editor.get() == "最新人工输入"
    assert app._deferred_save_uncertain


@pytest.mark.parametrize("cannot_read", [False, True])
def test_main_canvas_mark_preserves_off_focus_draft_before_redrawing(tmp_path, cannot_read):
    from picture_capture.models import Entry
    from picture_capture.ui import canvas_pointer_workflow as pointer

    draft = "人工新草稿𠯩"
    app, a, b = case(
        tmp_path, lambda a, b: [(Editor(draft, error=tk.TclError if cannot_read else None), a)],
    )
    app.image = SimpleNamespace(width=640, height=480, size=(640, 480))
    app.ref_box_controller = SimpleNamespace(pointer_active=False)
    app.original_xy = lambda _event: (30, 80)
    app.guard = lambda: True
    app._section_editing = False
    app._auxiliary_controller = SimpleNamespace(delete_at_chip=lambda *_: False)
    app.auxiliary_mode_var = app.polygon_draw_var = SimpleNamespace(get=lambda: False)
    app._current_effective_profile_settings = lambda: None
    app.current_index = 0
    app._get_cached_display_geometry = lambda: SimpleNamespace(
        source_to_canonical=lambda x, y: (x, y),
        canonical_to_source=lambda x, y: (x, y),
        top=0, bottom=480, column_starts=[30],
    )
    app.page_sections = []
    app.review_window = None
    app._sync_entry_editor_texts = lambda: sync(app)
    actions, status = [], []
    app._queue_proofreading_add_evidence = lambda x, y: actions.append(("evidence", a.word))
    app._sort_entries_reading_order = lambda: None
    app.redraw = lambda: actions.append(("redraw", a.word))
    app.status_var = SimpleNamespace(set=status.append)
    deps = SimpleNamespace(
        nearest_polygon_segment=None, WordEntry=Entry,
        entry_allowed_by_page_template=lambda *_: True,
        v_is_inside_sections=None, column_index_for_click=lambda *_: 0,
    )

    pointer.canvas_left_click(app, deps, SimpleNamespace(state=0))
    assert pdic_path(app.current_page).read_bytes() == b"before"
    if cannot_read:
        assert app.entries == [a, b] and not actions
        assert "文字仍保留" in status[0]
    else:
        assert len(app.entries) == 3 and (app.entries[-1].x, app.entries[-1].y) == (30, 80)
        assert actions == [("evidence", draft), ("redraw", draft)]


@pytest.mark.parametrize("cannot_read", [False, True])
def test_quick_visual_checkbox_does_not_destroy_unstaged_text(tmp_path, cannot_read):
    from picture_capture.ui import quick_settings_apply as quick

    app, a, b = case(tmp_path, lambda a, b: [(Editor("手工𠯩", error=tk.TclError if cannot_read else None), a)])
    app.settings = SimpleNamespace(show_rulers=True)
    app._sync_entry_editor_texts = lambda: sync(app)
    attempts = []
    app.status_var = SimpleNamespace(set=lambda value: attempts.append(("status", value)))
    app._hide_ruler_hint = lambda: None
    app._quick_parameter_changed = lambda **_: attempts.append(("defer", a.word))
    app.redraw = lambda: attempts.append(("redraw", a.word))
    value = False

    def set_value(new):
        nonlocal value
        value = new

    variable = SimpleNamespace(get=lambda: value, set=set_value)
    quick._apply_overlay_visibility_toggle(app, "show_rulers", variable)
    if cannot_read:
        assert value is True and app.settings.show_rulers is True
        assert len(attempts) == 1 and attempts[0][0] == "status"
    else:
        assert value is False and app.settings.show_rulers is False
        assert attempts == [("defer", "手工𠯩"), ("redraw", "手工𠯩")]


def test_delayed_quick_repaint_refuses_unreadable_editor_before_settings_mutation(tmp_path):
    from picture_capture.ui import quick_settings_apply as quick

    app, a, b = case(tmp_path, lambda a, b: [(Editor("draft", error=tk.TclError), a)])
    app._sync_entry_editor_texts = lambda: sync(app)
    notices = []
    app.status_var = SimpleNamespace(set=notices.append)
    deps = dict.fromkeys((
        "LAYOUT_PERCENT_AXES", "_layout_percent_to_pixels", "normalize_content_font_setting",
        "language_effective_settings", "LENS_MODE_VALUES", "re",
    ))
    assert quick.apply_quick_settings(app, silent_errors=True, persist=True, deps=deps) is False
    assert notices and "文字仍保留" in notices[0]
    assert a.word == "甲"


@pytest.mark.parametrize("cannot_read", [False, True])
def test_resolved_appearance_stages_before_theme_mutation(tmp_path, cannot_read, monkeypatch):
    from picture_capture.ui import appearance_resolution, simple_page_controls, workspace_tools

    draft = "主題草稿啁𠯩"
    app, a, b = case(tmp_path, lambda a, b: [(Editor(draft, error=tk.TclError if cannot_read else None), a)])
    app.appearance_mode = "light"
    app._sync_entry_editor_texts = lambda: sync(app)
    actions = []
    app.status_var = SimpleNamespace(set=lambda text: actions.append(("status", text)))
    app._configure_global_appearance = lambda: actions.append(("theme", a.word))
    app._configure_main_workspace_styles = lambda: None
    app._apply_current_appearance = lambda root: None
    app._schedule_page_cell_overlay_refresh = lambda: None
    app.image = object()
    app.redraw = lambda: actions.append(("redraw", a.word))
    monkeypatch.setattr(workspace_tools, "refresh_macaron_action_buttons", lambda root: None)
    monkeypatch.setattr(workspace_tools, "refresh_compact_header_buttons", lambda root: None)
    monkeypatch.setattr(simple_page_controls, "refresh_compact_range_appearance", lambda root: None)
    result = appearance_resolution.apply_resolved_appearance(
        app, "dark", deps={"normalize_appearance_mode": str, "appearance_palette": lambda _: {}, "tk": tk},
    )
    assert pdic_path(app.current_page).read_bytes() == b"before"
    if cannot_read:
        assert result is False and app.appearance_mode == "light"
        assert a.word == "甲" and len(actions) == 1 and actions[0][0] == "status"
    else:
        assert result is True and app.appearance_mode == "dark"
        assert actions == [("theme", draft), ("redraw", draft)]


def test_failed_explicit_theme_selection_restores_preference_label_without_persisting():
    from picture_capture.ui.main_appearance_policy import set_appearance_mode

    labels = {"system": "System", "light": "Light", "dark": "Dark"}
    state = ["Dark"]  # the UI selector changed before invoking its callback
    calls = []
    app = SimpleNamespace(
        appearance_preference="system",
        appearance_mode="light",
        appearance_mode_var=SimpleNamespace(get=lambda: state[0], set=lambda value: state.__setitem__(0, value)),
        _apply_resolved_appearance=lambda mode: False,
        _cancel_system_appearance_poll=lambda: calls.append("cancel"),
        _schedule_system_appearance_poll=lambda **_: calls.append("schedule"),
        _save_session_state=lambda: calls.append("persist"),
    )
    set_appearance_mode(app, "dark", deps={"normalize_appearance_preference": str, "APPEARANCE_MODE_LABELS": labels})
    assert app.appearance_preference == "system" and state == ["System"] and not calls
