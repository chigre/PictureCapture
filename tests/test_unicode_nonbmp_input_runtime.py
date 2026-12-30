import ast
from collections import deque
import pytest
from pathlib import Path
from types import SimpleNamespace

import picture_capture.ui.unicode_nonbmp_input as nonbmp
from picture_capture.ui.unicode_nonbmp_input import (
    attach_nonbmp_unicode_input,
    close_nonbmp_unicode_input,
    TextSnapshot,
    contains_non_bmp,
    legacy_tk_renderings,
    plan_non_bmp_repair,
)


RARE_CJK = "𨤆"  # U+28906, CJK Unified Ideographs Extension B


def test_reported_character_is_non_bmp_extension_b():
    assert ord(RARE_CJK) == 0x28906
    assert contains_non_bmp(RARE_CJK)
    assert not contains_non_bmp("词条")


def test_legacy_tk_rendering_models_windows_surrogate_loss():
    renderings = legacy_tk_renderings(RARE_CJK)
    assert "??" in renderings
    assert "��" in renderings


def test_repair_replaces_question_pair_at_cursor():
    current = TextSnapshot("abc??def", 5)
    repaired = plan_non_bmp_repair(current, RARE_CJK)
    assert repaired == TextSnapshot(f"abc{RARE_CJK}def", 4, None)


def test_repair_restores_commit_that_tk_dropped_entirely():
    previous = TextSnapshot("abc", 3)
    current = TextSnapshot("abc", 3)
    repaired = plan_non_bmp_repair(current, RARE_CJK, previous)
    assert repaired == TextSnapshot(f"abc{RARE_CJK}", 4, None)


def test_repair_preserves_selection_replacement_semantics():
    previous = TextSnapshot("abcXYZdef", 6, (3, 6))
    current = TextSnapshot("abc??def", 5)
    repaired = plan_non_bmp_repair(current, RARE_CJK, previous)
    assert repaired == TextSnapshot(f"abc{RARE_CJK}def", 4, None)


def test_repair_handles_mixed_bmp_and_non_bmp_commit():
    committed = f"甲{RARE_CJK}乙"
    assert "甲??乙" in legacy_tk_renderings(committed)
    current = TextSnapshot("前甲??乙后", 5)
    repaired = plan_non_bmp_repair(current, committed)
    assert repaired == TextSnapshot(f"前{committed}后", 4, None)


def test_already_correct_non_bmp_commit_is_never_duplicated():
    current = TextSnapshot(f"abc{RARE_CJK}", 4)
    assert plan_non_bmp_repair(current, RARE_CJK) is None


def test_bmp_commits_are_outside_compatibility_path():
    current = TextSnapshot("汉", 1)
    assert plan_non_bmp_repair(current, "汉") is None


def test_bridge_requirement_is_windows_tk8_only(monkeypatch):
    class TkProxy:
        def __init__(self, patchlevel: str) -> None:
            self.patchlevel = patchlevel

        def call(self, *args):
            assert args == ("info", "patchlevel")
            return self.patchlevel

    monkeypatch.setattr(nonbmp.platform, "system", lambda: "Linux")
    assert not nonbmp._needs_windows_tk8_bridge(SimpleNamespace(tk=TkProxy("8.6.14")))

    monkeypatch.setattr(nonbmp.platform, "system", lambda: "Windows")
    assert nonbmp._needs_windows_tk8_bridge(SimpleNamespace(tk=TkProxy("8.6.14")))
    assert not nonbmp._needs_windows_tk8_bridge(SimpleNamespace(tk=TkProxy("9.0.0")))


def test_attach_is_noop_when_bridge_not_required(monkeypatch):
    app = SimpleNamespace()
    monkeypatch.setattr(nonbmp, "_needs_windows_tk8_bridge", lambda _app: False)
    assert attach_nonbmp_unicode_input(app) is None
    assert app._pc_nonbmp_unicode_bridge is None


def test_attach_once_and_close_are_explicit_and_idempotent(monkeypatch):
    events = []

    class Bridge:
        def __init__(self, app) -> None:
            events.append(("attach", app))
            self.closed = 0

        def close(self) -> None:
            self.closed += 1
            events.append(("close", self.closed))

    app = SimpleNamespace()
    monkeypatch.setattr(nonbmp, "_needs_windows_tk8_bridge", lambda _app: True)
    monkeypatch.setattr(nonbmp, "_WindowsNonBmpBridge", Bridge)

    first = attach_nonbmp_unicode_input(app)
    second = attach_nonbmp_unicode_input(app)
    assert first is second
    assert [kind for kind, _value in events] == ["attach"]

    close_nonbmp_unicode_input(app)
    close_nonbmp_unicode_input(app)
    assert first.closed == 1
    assert app._pc_nonbmp_unicode_bridge is None
    assert [kind for kind, _value in events] == ["attach", "close"]


def test_app_owns_nonbmp_bridge_lifecycle_without_gui_installer():
    root = Path(__file__).resolve().parents[1]
    package = root / "src" / "picture_capture"
    app_source = (package / "app.py").read_text(encoding="utf-8")
    gui_source = (package / "bootstrap" / "gui.py").read_text(encoding="utf-8")
    guard = (root / "scripts" / "architecture_guard.py").read_text(encoding="utf-8")

    assert not (package / "unicode_nonbmp_input_runtime.py").exists()
    assert (package / "ui/unicode_nonbmp_input.py").exists()
    assert not (package / "unicode_nonbmp_input.py").exists()
    assert "install_nonbmp_unicode_input" not in gui_source
    assert '"unicode_nonbmp_input_runtime.py"' not in guard

    tree = ast.parse(app_source)
    app_class = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "PictureCaptureApp"
    )
    methods = {
        node.name: node
        for node in app_class.body
        if isinstance(node, ast.FunctionDef)
    }
    init_facade = ast.get_source_segment(app_source, methods["__init__"]) or ""
    init_text = (package / "ui/main_app_initialization.py").read_text(encoding="utf-8")
    assert "_main_app_initialization.initialize_main_app(" in init_facade
    destroy_text = ast.get_source_segment(app_source, methods["destroy"]) or ""
    assert "attach_nonbmp_unicode_input(self)" in init_text
    assert init_text.rstrip().endswith("attach_nonbmp_unicode_input(self)")
    assert "close_nonbmp_unicode_input(self)" in destroy_text
    assert "super().destroy()" in destroy_text
    assert destroy_text.index("close_nonbmp_unicode_input(self)") < destroy_text.index(
        "super().destroy()"
    )


def test_nonbmp_bridge_releases_its_own_pending_tcl_poll(monkeypatch):
    import tkinter as tk

    # Tcl has the actual Tkinter scheduling API even without a display or
    # the Windows native hook. Keep an unrelated timer to check ownership.
    app = tk.Tcl()
    other = app.after(1000, lambda: None)
    monkeypatch.setattr(nonbmp._WindowsNonBmpBridge, "_install_hooks", lambda self: None)
    bridge = nonbmp._WindowsNonBmpBridge(app)
    pending = set(app.tk.splitlist(app.tk.call("after", "info")))
    assert len(pending) == 2 and other in pending
    bridge.close()
    bridge.close()
    assert app.tk.splitlist(app.tk.call("after", "info")) == (other,)
    app.after_cancel(other)


def test_owned_repair_does_not_replace_preexisting_literal_question_marks():
    previous = TextSnapshot("abc??def", 5)
    assert plan_non_bmp_repair(previous, RARE_CJK, previous) == TextSnapshot(
        f"abc??{RARE_CJK}def", 6,
    )


def test_owned_repair_rejects_unrelated_newer_input_and_cursor_movement():
    previous = TextSnapshot("abcXYZdef", 6, (3, 6))
    assert plan_non_bmp_repair(TextSnapshot("abc??different", 5), RARE_CJK, previous) is None
    assert plan_non_bmp_repair(TextSnapshot("abc??def", 2), RARE_CJK, previous) is None


def test_stale_native_commit_cannot_repair_newly_focused_widget(monkeypatch):
    bridge = object.__new__(nonbmp._WindowsNonBmpBridge)
    old, new = object(), object()
    previous = nonbmp._FocusSnapshot(old, TextSnapshot("old", 3), 10.0, 20)
    bridge._capture_focus = lambda: nonbmp._FocusSnapshot(new, TextSnapshot("new??", 5), 10.2, 20)
    writes = []
    monkeypatch.setattr(nonbmp, "_write_widget_snapshot", lambda w, s: writes.append((w, s)))
    bridge._process_one(nonbmp.NativeCommit(RARE_CJK, "ime", 10.1, 20, previous))
    # Even a reused native handle does not establish the Python widget owner.
    assert writes == []

def test_owned_dropped_repeat_retains_existing_character():
    previous = TextSnapshot(f"abc{RARE_CJK}", 4)
    assert plan_non_bmp_repair(previous, RARE_CJK, previous) == TextSnapshot(
        f"abc{RARE_CJK}{RARE_CJK}", 5,
    )


@pytest.mark.parametrize("reason", ["allowed", "blocked", "disabled", "refocused", "edited", "expired", "target_changed"])
def test_native_repair_checks_frozen_owner_edit_permission_and_current_value(monkeypatch, reason):
    bridge = object.__new__(nonbmp._WindowsNonBmpBridge)
    events = []
    widget = SimpleNamespace(
        cget=lambda _: "disabled" if reason == "disabled" else "normal",
        event_generate=lambda e: events.append(e),
    )
    before = nonbmp._FocusSnapshot(widget, TextSnapshot("abc", 3), 10.0, 42)
    current = nonbmp._FocusSnapshot(widget, TextSnapshot("abc??", 5),
                                     20.0 if reason == "expired" else 10.2,
                                     43 if reason == "target_changed" else 42)
    seen = []
    def capture():
        if len(seen) and reason == "refocused":
            return nonbmp._FocusSnapshot(object(), TextSnapshot("abc??", 5), 10.3, 42)
        if len(seen) and reason == "edited":
            return nonbmp._FocusSnapshot(widget, TextSnapshot("abc??new", 8), 10.3, 42)
        return current
    def guard(_event):
        seen.append(True)
        return "break" if reason == "blocked" else None
    widget._pc_native_edit_guard = guard
    bridge._capture_focus = capture
    writes = []
    monkeypatch.setattr(nonbmp, "_write_widget_snapshot", lambda w,s: writes.append((w,s)) or True)
    bridge._process_one(nonbmp.NativeCommit(RARE_CJK, "ime", 10.1, 42, before))
    if reason == "allowed":
        assert writes == [(widget, TextSnapshot(f"abc{RARE_CJK}", 4))]
        assert events == ["<<Modified>>"]
    else:
        assert writes == [] and events == []


def test_native_queue_preserves_owner_and_rejects_cross_window_surrogates(monkeypatch):
    bridge = object.__new__(nonbmp._WindowsNonBmpBridge)
    bridge._commits = deque()
    bridge._pending_high_surrogate = None
    bridge._last_native = None
    bridge._composition_snapshot = None
    owner = object()
    before = nonbmp._FocusSnapshot(owner, TextSnapshot("abc", 3), 10.0, 42)
    bridge._last_snapshot = before
    monkeypatch.setattr(nonbmp.time, "monotonic", lambda: 10.1)
    high, low = 0xD842, 0xDFE9
    bridge._queue_char_unit(high, 42)
    bridge._queue_char_unit(low, 43)
    assert not bridge._commits
    bridge._queue_char_unit(high, 42)
    bridge._queue_char_unit(low, 42)
    bridge._queue_char_unit(high, 42)
    bridge._queue_char_unit(low, 42)
    assert len(bridge._commits) == 2
    assert all(c.text == "𠯩" and c.previous is before and c.target_hwnd == 42 for c in bridge._commits)
    bridge._queue_commit("𠯩", "ime", 42)
    assert len(bridge._commits) == 2  # matching alternate-source duplicate
    bridge._last_snapshot = nonbmp._FocusSnapshot(object(), TextSnapshot("new", 3), 10.1, 43)
    bridge._queue_commit("𠯩", "ime", 43)
    assert len(bridge._commits) == 3
    assert bridge._commits[0].previous is before


@pytest.mark.parametrize("start,end,caret,expected", [
    (0, 1, 1, TextSnapshot("啁𠯩尾", 1, (0, 1))),
    (1, 2, 2, TextSnapshot("啁𠯩尾", 2, (1, 2))),
    (2, 3, 2, TextSnapshot("啁𠯩尾", 2, (1, 2))),
    (1, 3, 3, TextSnapshot("啁𠯩尾", 2, (1, 2))),
    (0, 3, 2, TextSnapshot("啁𠯩尾", 2, (0, 2))),
    (0, 0, 0, TextSnapshot("啁𠯩尾", 0)),
])
@pytest.mark.parametrize("kind", ["Entry", "Text"])
@pytest.mark.parametrize("partial", ["啁\ud842", "啁\udcf0\udca0"])
def test_native_snapshot_expands_split_selection_and_handles_zero_mark(start,end,caret,expected,kind,partial):
    prefixes = ["", "啁", partial, "啁𠯩", "啁𠯩尾"]
    marks = {"insert": caret, "sel.first": start, "sel.last": end}
    widget = SimpleNamespace(
        winfo_class=lambda: kind,
        get=lambda *args: (prefixes[marks[args[1]]]
                           if args and args[1] in marks else prefixes[-1]),
        index=lambda mark: marks[mark],
        selection_present=lambda: start != end,
        tag_ranges=lambda _: ("sel.first", "sel.last") if start != end else (),
    )
    assert nonbmp._read_widget_snapshot(widget) == expected


@pytest.mark.parametrize("message,focus,expected", [
    (42, 0, True),  # exact native address, no OS foreground in a hosted runner
    (100, 0, None),  # shared ancestor without a focus witness
    (42, 100, True),  # exact editor with shared native focus
    (100, 42, True),  # ancestor routes to uniquely focused editor
    (100, 100, False),  # shared ancestor can only repair observed damage
    (43, 100, None),  # sibling editor message
    (100, 999, None),  # unrelated native focus
])
def test_native_message_proof_separates_tk_widget_and_win32_focus(message, focus, expected):
    snapshot = nonbmp._FocusSnapshot(object(), TextSnapshot("abc", 3), 10.0, 42, focus)
    is_child = lambda parent, child: (parent, child) in {(100, 42), (100, 43)}
    assert nonbmp._native_message_proof(snapshot, message, focus, is_child) is expected
    assert nonbmp._native_message_proof(snapshot, message, focus + 1, is_child) is None


def test_ancestor_commit_without_observed_damage_cannot_invent_input():
    previous = TextSnapshot("abc", 3)
    assert plan_non_bmp_repair(previous, RARE_CJK, previous, allow_dropped=False) is None
    assert plan_non_bmp_repair(TextSnapshot("abc??", 5), RARE_CJK, previous,
                               allow_dropped=False) == TextSnapshot(f"abc{RARE_CJK}", 4)


def test_native_focus_change_during_queued_repair_is_rejected(monkeypatch):
    bridge = object.__new__(nonbmp._WindowsNonBmpBridge)
    bridge._commits = deque()
    bridge._last_native = None
    bridge._composition_snapshot = None
    widget = SimpleNamespace(cget=lambda _: "normal")
    previous = nonbmp._FocusSnapshot(widget, TextSnapshot("abc", 3), 10.0, 42, 100)
    bridge._last_snapshot = previous
    bridge._native_is_child = lambda parent, child: (parent, child) == (100, 42)
    monkeypatch.setattr(nonbmp.time, "monotonic", lambda: 10.1)
    bridge._queue_commit(RARE_CJK, "ime", 100, 100)
    commit = bridge._commits.popleft()
    assert commit.target_hwnd == 42 and commit.native_focus_hwnd == 100 and not commit.allow_dropped
    bridge._capture_focus = lambda: nonbmp._FocusSnapshot(widget, TextSnapshot("abc??", 5), 10.2, 42, 200)
    writes = []
    monkeypatch.setattr(nonbmp, "_write_widget_snapshot", lambda w, s: writes.append(s))
    bridge._process_one(commit)
    assert writes == []

@pytest.mark.parametrize("rendered", ["啁�尾", "啁?尾", "啁??尾", "啁��尾"])
def test_direct_witness_repairs_short_replacement_without_touching_literal_marks(rendered):
    before = TextSnapshot("原?��末", 4)
    committed = "啁𠯩尾"
    current = TextSnapshot(before.text[:4] + rendered + before.text[4:], 4 + len(rendered))
    assert plan_non_bmp_repair(current, committed, before) == TextSnapshot(
        "原?��" + committed + "末", 4 + len(committed))
    # No earlier snapshot means no new one-glyph heuristic.
    if rendered in {"啁�尾", "啁?尾"}:
        assert plan_non_bmp_repair(current, committed) is None
        assert plan_non_bmp_repair(current, committed, before, allow_dropped=False) is None


def test_direct_mixed_native_rendering_requires_exact_context_and_caret():
    before = TextSnapshot("甲旧詞乙", 3, (1, 3))
    current = TextSnapshot("甲𠯩?��乙", 5)
    commit = "𠯩𨤆𠯩"
    assert plan_non_bmp_repair(current, commit, before) == TextSnapshot("甲" + commit + "乙", 4)
    assert plan_non_bmp_repair(current, commit, before, allow_dropped=False) is None
    assert plan_non_bmp_repair(TextSnapshot(current.text, 4), commit, before) is None
    assert plan_non_bmp_repair(TextSnapshot(current.text+"改", 5), commit, before) is None
    assert plan_non_bmp_repair(TextSnapshot(current.text, 5, (2, 4)), commit, before) is None


@pytest.mark.parametrize("rendered", ["?�", "𠯩�", "??��", "𠯩𨤆"])
def test_poll_repairs_consecutive_native_pairs_as_one_proven_transition(monkeypatch, rendered):
    bridge = object.__new__(nonbmp._WindowsNonBmpBridge)
    bridge._closed = False
    bridge._composition_active = False
    bridge._composition_snapshot = None
    bridge._commits = deque()
    bridge._last_native = None
    bridge._pending_high_surrogate = None
    modified = []
    widget = SimpleNamespace(cget=lambda _: "normal",
                             event_generate=lambda name: modified.append(name))
    before = nonbmp._FocusSnapshot(widget, TextSnapshot("前尾", 1), 10., 42, 100)
    bridge._last_snapshot = before
    bridge._native_is_child = lambda *_: False
    monkeypatch.setattr(nonbmp.time, "monotonic", lambda: 10.005)
    # Real queue API, not an already-concatenated fixture.
    for character in "𠯩𨤆":
        code = ord(character) - 0x10000
        bridge._queue_char_unit(0xd800 + (code >> 10), 42, 100)
        bridge._queue_char_unit(0xdc00 + (code & 0x3ff), 42, 100)
    assert len(bridge._commits) == 2
    current = TextSnapshot("前" + rendered + "尾", 1 + len(rendered))
    bridge._capture_focus = lambda: nonbmp._FocusSnapshot(widget, current, 10.01, 42, 100)
    writes = []
    monkeypatch.setattr(nonbmp, "_write_widget_snapshot",
                        lambda w, value: writes.append((w, value)) or True)
    bridge._schedule_poll = lambda: None
    bridge._poll()
    assert not bridge._commits
    if rendered == "𠯩𨤆":
        assert not writes and not modified
    else:
        assert writes == [(widget, TextSnapshot("前𠯩𨤆尾", 3))]
        assert modified == ["<<Modified>>"]
