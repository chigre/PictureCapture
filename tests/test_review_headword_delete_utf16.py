import os
import json
import subprocess
import sys
import tkinter as tk

import pytest

from picture_capture.ui.widgets.headword_delete import (
    _delete_utf16_split, _scalar_delete_span, _utf16_offsets,
)


@pytest.mark.parametrize(("caret", "selection", "backward", "target"), [
    (1, None, False, (1, 2)), (2, None, False, (1, 2)),
    (3, None, True, (1, 2)), (2, None, True, (1, 2)),
    (3, None, False, (2, 3)), (4, None, True, (2, 3)),
    (0, (2, 4), False, (1, 3)), (0, (2, 2), False, (1, 2)),
    (4, (2, 2), True, (1, 2)), (0, (1, 1), False, (0, 1)), (4, None, False, None),
])
def test_delete_span_never_leaves_half_a_utf16_pair(caret, selection, backward, target):
    assert _scalar_delete_span(
        _utf16_offsets("詞𠀋尾"), caret, selection, backward=backward,
    ) == target


@pytest.mark.parametrize("prefix", [
    "啁\ud842", "啁\udcf0", "啁\udcf0\udca0", "啁\udcf0\udca0\udcaf",
    "啁𠯩", "啁\ud842\udfe9", "啁\ud843",
])
@pytest.mark.parametrize("action", ["delete", "backspace", "selection"])
def test_vertical_split_native_prefix_representations(prefix, action):
    # Windows Tk can return a lone high surrogate where Linux Tk 8.6
    # returns escaped bytes. The full logical value is intact in both.
    class Vertical(tk.Text):
        def __init__(self):
            self.value = "啁𠯩尾"
            self.tk = self

        def cget(self, name):
            assert name == "state"
            return "normal"

        def call(self, *args):
            assert args == ("string", "length", self.value)
            return 4

        def get(self, start, end):
            if end == "end-1c":
                return self.value
            if end == "sel.last":
                return "啁𠯩"
            return prefix

        def tag_ranges(self, name):
            return ("sel.first", "sel.last") if action == "selection" else ()

        def replace(self, start, end, text):
            self.value = text

        def tag_remove(self, *args):
            pass

        def mark_set(self, *args):
            pass

        def see(self, *args):
            pass

    widget = Vertical()
    assert _delete_utf16_split(widget, backward=action == "backspace")
    # An unrelated high surrogate must not authorize losing any text.
    # Full-prefix Delete removes the following BMP character; a half
    # character selection or partial prefix removes the complete scalar.
    if prefix == "啁\ud843":
        expected = "啁𠯩尾"
    elif prefix in ("啁𠯩", "啁\ud842\udfe9") and action != "backspace":
        expected = "啁𠯩"
    else:
        expected = "啁尾"
    assert widget.value == expected


# Each combination gets a new Tcl/Tk process and the same native focus,
# map, and one-event delivery requirements as the original regression.
_NATIVE_KEY_SCRIPT = r"""
import faulthandler
import json
import sys
# Keep the existing 30-second parent timeout; show the native call where
# an intermittent runner stall occurs rather than hiding it with a retry.
faulthandler.dump_traceback_later(20, exit=False)
import tkinter as tk
from picture_capture.ui.widgets.headword_delete import bind_headword_keyboard
from picture_capture.ui.widgets.vertical_word import VerticalWordText

kind, key, position, word = sys.argv[1:]
root = tk.Tk()
try:
    if kind == "vertical":
        widget = VerticalWordText(root, height=1)
        widget.insert(0, word)
    elif kind == "bound":
        variable = tk.StringVar(root, value=word)
        widget = tk.Entry(root, textvariable=variable)
    else:
        # Exercise an Entry without optional preview/variable wiring.
        widget = tk.Entry(root)
        widget.insert(0, word)
    utf16 = int(root.tk.call("string", "length", word)) > len(word)
    widget.pack()
    seen = []
    modified = "-" in key
    physical_key = key
    state = 0
    if modified:
        modifier, physical_key = key.split("-", 1)
        state = {"Control": 0x4, "Shift": 0x1, "Alt": 0x8}[modifier]
    copy_action = key in ("Copy", "CopyReadonly")
    clear_action = key.removeprefix("Blocked") == "Clear"
    edit_case = clear_action or copy_action or modified or key in ("a", "Cut", "Paste", "BlockedCut", "BlockedPaste")
    repair_action = key == "Repair"
    clipboard_action = clear_action or copy_action or key.removeprefix("Blocked") in ("Cut", "Paste")
    clear_guards = []

    def clipboard_guard(_event):
        if clear_action:
            clear_guards.append(key)
        else:
            seen.append(key)
        return "break" if key.startswith("Blocked") else None

    bind_headword_keyboard(widget, lambda event: seen.append(event.keysym),
                           clipboard_guard=clipboard_guard)
    if clear_action:
        tag = "PC_ClearTestObserver"
        widget.bindtags((tag, *widget.bindtags()))
        widget.bind_class(tag, "<<Clear>>", lambda _e: seen.append(key))
    if copy_action:
        # Observe one actual virtual event before the native/product binding.
        # Copy is read-only and must not call the page mutation guard.
        tag = "PC_CopyTestObserver"
        widget.bindtags((tag, *widget.bindtags()))
        widget.bind_class(tag, "<<Copy>>", lambda _e: seen.append(key))
    if repair_action:
        cursor = 3
    elif edit_case:
        cursor = 2 if utf16 and position.startswith("half") else (3 if utf16 else 2)
        root.clipboard_clear()
        root.clipboard_append("甲")
    elif position == "selection-away":
        cursor = 0
    elif position == "before":
        cursor = 1
    elif position == "after":
        cursor = 3 if utf16 else 2
    else:
        # Tk 8.6 can split a supplementary character in two logical units.
        # Tk 9 does not have such an index, so use the corresponding scalar.
        cursor = 2 if utf16 or key == "BackSpace" else 1
    widget.icursor(cursor)
    if position in ("selection", "selection-away"):
        widget.selection_range(1 if not utf16 else 2, 2 if not utf16 else 3)
    elif edit_case and position.endswith("selection"):
        first = 2 if utf16 and position.startswith("half") else 1
        last = 2 if utf16 and position.startswith("leading") else (3 if utf16 else 2)
        widget.selection_range(first, last)
    if key == "CopyReadonly":
        widget.configure(state="disabled" if kind == "vertical" else "readonly")
    if copy_action:
        copy_marks = (widget.index("insert"), tuple(widget.tag_ranges("sel"))) if kind == "vertical" else (
            widget.index("insert"), widget.index("sel.first"), widget.index("sel.last"))

    # Aqua's update() drains the entire native event queue, including
    # unrelated focus/window events. A runner has stalled here before the
    # key was even sent. Drive the actual GUI event loop instead, requiring
    # a mapped, focused widget and one queued key delivery. No event retries.
    phase = "waiting for mapping"
    errors = []

    def callback_error(kind, value, traceback):
        errors.append(value.with_traceback(traceback))
        root.quit()

    root.report_callback_exception = callback_error

    def wait_for_mapping():
        global phase
        if not widget.winfo_ismapped():
            root.after(10, wait_for_mapping)
            return
        phase = "waiting for focus"
        widget.focus_force()
        root.after(10, wait_for_focus)

    def wait_for_focus():
        global phase
        if widget.focus_get() != widget:
            root.after(10, wait_for_focus)
            return
        phase = "waiting for key delivery"
        if repair_action:
            import time
            from collections import deque
            from picture_capture.ui import unicode_nonbmp_input as native
            hwnd = widget.winfo_id()
            bridge = object.__new__(native._WindowsNonBmpBridge)
            bridge.app = root
            bridge._commits = deque()
            bridge._last_native = None
            bridge._composition_snapshot = None
            native_hwnd = 0
            if sys.platform == "win32":
                import ctypes
                from ctypes import wintypes
                get_focus = ctypes.windll.user32.GetFocus
                get_focus.argtypes = []
                get_focus.restype = wintypes.HWND
                is_child = ctypes.windll.user32.IsChild
                is_child.argtypes = [wintypes.HWND, wintypes.HWND]
                is_child.restype = wintypes.BOOL
                bridge._native_get_focus = get_focus
                bridge._native_is_child = is_child
                native_hwnd = int(get_focus() or 0)
            now = time.monotonic()
            # Use the actual Tk editor HWND and actual native focus token.
            # Windows may give a parent/proxy (or zero in hosted runners);
            # a synthetic direct message to the real editor must still
            # have an exact logical owner. Never equate the two handles.
            bridge._last_snapshot = native._FocusSnapshot(
                widget, native.TextSnapshot("啁尾", 1), now - 0.01, hwnd, native_hwnd)
            bridge._queue_commit("𠯩", "ime", hwnd, native_hwnd)
            assert len(bridge._commits) == 1, (hwnd, native_hwnd)
            commit = bridge._commits.popleft()
            assert commit.target_hwnd == hwnd and commit.previous.widget is widget
            assert commit.native_focus_hwnd == native_hwnd and commit.allow_dropped
            bridge._process_one(commit)
        elif clipboard_action:
            widget.event_generate("<<Copy>>" if copy_action else f"<<{key.removeprefix('Blocked')}>>", when="tail")
        else:
            widget.event_generate("<KeyPress>", keysym=physical_key, state=state, when="tail")
        root.after(10, wait_for_key)

    def wait_for_key():
        global phase
        if not seen:
            root.after(10, wait_for_key)
            return
        phase = "key delivered"
        root.quit()

    root.after(0, wait_for_mapping)
    # Fail with the actual waiting phase; the parent still enforces 30 s,
    # including startup and destruction, if Tk itself stops dispatching.
    root.after(25000, root.quit)
    root.mainloop()
    if errors:
        raise errors[0]
    assert phase == "key delivered", phase
    assert seen == [physical_key if modified else key]
    if repair_action:
        assert widget.get() == "啁𠯩尾", ascii(widget.get())
        # The compatibility bridge only runs on Tk 8 on Windows.
        if int(root.tk.call("string", "length", widget.get())) > len(widget.get()):
            from picture_capture.ui import unicode_nonbmp_input as native
            assert native._read_widget_snapshot(widget) == native.TextSnapshot("啁𠯩尾", 2)
    elif edit_case:
        if clear_action:
            assert clear_guards == [key], clear_guards
        if (sys.platform == "win32" and utf16 and kind in ("bound", "unbound")
                and key in ("Control-BackSpace", "Shift-BackSpace", "Alt-BackSpace")
                and position.endswith("caret")):
            assert widget.get() == "啁尾 alpha", ascii(widget.get())
        if copy_action:
            current_marks = (widget.index("insert"), tuple(widget.tag_ranges("sel"))) if kind == "vertical" else (
                widget.index("insert"), widget.index("sel.first"), widget.index("sel.last"))
            assert current_marks == copy_marks, (copy_marks, current_marks)
        print(json.dumps({"value": widget.get(), "clipboard": root.clipboard_get()}))
    else:
        # Scalar-indexed Tk has no half mark. Keep its native Text
        # selection-away behavior (delete at caret), not a forced adapter
        # policy on Tk9. Entry's native selection behavior is unchanged.
        expected = (word[1:] if position == "selection-away" and not utf16 and kind == "vertical"
                    else word[0] + word[2:])
        assert widget.get() == expected, ascii(widget.get())
finally:
    root.destroy()
    faulthandler.cancel_dump_traceback_later()
"""


def _assert_native_key(kind, key, position, word):
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        pytest.skip("Tk display unavailable")
    try:
        result = subprocess.run(
            [sys.executable, "-c", _NATIVE_KEY_SCRIPT, kind, key, position, word],
            capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        # TimeoutExpired carries bytes even with text=True. Preserve the
        # traceback in pytest output and still fail the original contract.
        detail = (exc.stderr or b"").decode("utf-8", errors="replace")
        pytest.fail(f"Native Tk key test exceeded 30 seconds:\n{detail}", pytrace=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize(("key", "before_pair"), [("Delete", True), ("BackSpace", False)])
def test_native_key_removes_complete_supplementary_character(vertical, key, before_pair):
    _assert_native_key("vertical" if vertical else "bound", key,
                       "before" if before_pair else "after", "詞𠀋尾")


@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
@pytest.mark.parametrize(("key", "position"), [
    ("Delete", "before"), ("Delete", "split"), ("BackSpace", "split"),
    ("BackSpace", "after"), ("Delete", "selection"),
])
def test_headword_editor_removes_complete_reported_character(kind, key, position):
    _assert_native_key(kind, key, position, "啁𠯩")


def test_unbound_entry_keeps_following_character():
    _assert_native_key("unbound", "BackSpace", "after", "詞𠀋尾")

@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
@pytest.mark.parametrize("key", ["a", "Cut", "Paste"])
def test_split_selection_matches_native_whole_scalar_edit(kind, key):
    # Paste selection conventions differ between Tk platforms. Compare the
    # same native action from a valid full-character selection, not an
    # invented platform-independent replacement policy.
    full = json.loads(_assert_native_key(kind, key, "full-selection", "啁𠯩尾"))
    half = json.loads(_assert_native_key(kind, key, "half-selection", "啁𠯩尾"))
    if key == "a":
        assert full == {"value": "啁a尾", "clipboard": "甲"}
    elif key == "Cut":
        assert full == {"value": "啁尾", "clipboard": "𠯩"}
    else:
        assert full["value"] in ("啁甲尾", "啁𠯩甲尾")
        assert full["clipboard"] == "甲"
    assert half == full


@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
@pytest.mark.parametrize("key", ["a", "Paste"])
def test_split_caret_inserts_without_splitting_characters(kind, key):
    full = json.loads(_assert_native_key(kind, key, "full-caret", "啁𠯩尾"))
    half = json.loads(_assert_native_key(kind, key, "half-caret", "啁𠯩尾"))
    assert full == {"value": "啁𠯩" + ("a" if key == "a" else "甲") + "尾",
                    "clipboard": "甲"}
    assert half == full


@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
@pytest.mark.parametrize("key", ["BlockedCut", "BlockedPaste"])
def test_clipboard_edit_guard_still_rejects_mutation(kind, key):
    result = json.loads(_assert_native_key(kind, key, "half-selection", "啁𠯩尾"))
    assert result == {"value": "啁𠯩尾", "clipboard": "甲"}

@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
def test_native_delayed_unicode_repair_uses_actual_focused_widget(kind):
    _assert_native_key(kind, "Repair", "after", "啁??尾")


@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
@pytest.mark.parametrize("key", ["Control-Delete", "Control-BackSpace", "Shift-BackSpace", "Alt-Delete", "Alt-BackSpace"])
@pytest.mark.parametrize("position", ["caret", "selection"])
def test_modified_deletion_from_split_mark_matches_native_whole_scalar(kind, key, position):
    # Let each native platform retain its modifier-specific deletion policy.
    # A half mark must behave exactly like the corresponding full mark,
    # and must never leave a lone surrogate, replacement or escaped bytes.
    full = json.loads(_assert_native_key(kind, key, "full-" + position, "啁𠯩尾 alpha"))
    half = json.loads(_assert_native_key(kind, key, "half-" + position, "啁𠯩尾 alpha"))
    assert half == full
    assert "\ufffd" not in half["value"]
    half["value"].encode("utf-8", errors="strict")


@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
@pytest.mark.parametrize("key", ["Copy", "CopyReadonly"])
def test_copy_half_selection_preserves_text_marks_and_complete_unicode_clipboard(kind, key):
    full = json.loads(_assert_native_key(kind, key, "full-selection", "啁𠯩尾"))
    half = json.loads(_assert_native_key(kind, key, "half-selection", "啁𠯩尾"))
    leading = json.loads(_assert_native_key(kind, key, "leading-half-selection", "啁𠯩尾"))
    assert full == half == leading == {"value": "啁𠯩尾", "clipboard": "𠯩"}


@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
def test_nonempty_split_selection_is_deleted_instead_of_unrelated_caret(kind):
    _assert_native_key(kind, "Delete", "selection-away", "啁𠯩尾")



@pytest.mark.parametrize("caret", [2, 3])
@pytest.mark.parametrize("bound", [True, False])
@pytest.mark.parametrize("modifier", [0x1, 0x4, 0x8])
def test_windows_entry_modified_backspace_replaces_whole_scalar(caret, bound, modifier):
    from types import SimpleNamespace
    from picture_capture.ui.widgets.headword_delete import bind_headword_keyboard

    class Entry(tk.Entry):
        def __init__(self):
            self.value = "啁𠯩尾 alpha"
            self.caret = caret
            self.tk = self
            self.bindings = {}

        def bind(self, event, callback):
            self.bindings[event] = callback

        def call(self, *args):
            if args == ("tk", "windowingsystem"):
                return "win32"
            assert args == ("string", "length", self.value)
            return len(self.value.encode("utf-16-le")) // 2

        def cget(self, name):
            return {"state": "normal", "textvariable": "word" if bound else ""}[name]

        def get(self):
            return self.value

        def index(self, name):
            assert name == "insert"
            return self.caret

        def selection_present(self):
            return False

        def selection_clear(self):
            pass

        def setvar(self, name, value):
            assert name == "word"
            self.value = value

        def delete(self, first, last):
            assert (first, last) == (0, tk.END)
            self.value = ""

        def insert(self, index, value):
            assert index == 0
            self.value = value

        def icursor(self, index):
            self.caret = index

    event = SimpleNamespace(keysym="BackSpace", state=modifier)
    widget = Entry()
    bind_headword_keyboard(widget, lambda _event: None)
    assert widget.bindings["<KeyPress>"](event) == "break"
    assert widget.value == "啁尾 alpha"
    assert widget.caret == 1
    # Do not intercept modifier deletion of ordinary characters or words.
    widget = Entry()
    bind_headword_keyboard(widget, lambda _event: None)
    widget.caret = 4
    assert widget.bindings["<KeyPress>"](event) is None
    assert widget.value == "啁𠯩尾 alpha"
    assert widget.caret == 4


@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
@pytest.mark.parametrize("key", ["Control-h", "Control-d", "Control-k", "Control-t"])
@pytest.mark.parametrize("position", ["caret", "selection"])
def test_native_control_shortcut_edits_whole_characters(kind, key, position):
    # Use the platform's own native class binding with an ordinary BMP
    # character as the oracle; no assumption that all OSes enable Emacs keys.
    # A supplementary character must behave as exactly one logical scalar.
    bmp = json.loads(_assert_native_key(kind, key, "full-" + position, "啁詞尾 alpha"))
    expected = dict(bmp, value=bmp["value"].replace("詞", "𠯩"))
    full = json.loads(_assert_native_key(kind, key, "full-" + position, "啁𠯩尾 alpha"))
    half = json.loads(_assert_native_key(kind, key, "half-" + position, "啁𠯩尾 alpha"))
    assert full == half == expected
    full["value"].encode("utf-8", errors="strict")
    half["value"].encode("utf-8", errors="strict")



@pytest.mark.parametrize("kind", ["bound", "vertical", "unbound"])
@pytest.mark.parametrize("key", ["Clear", "BlockedClear"])
@pytest.mark.parametrize("position", ["full-selection", "half-selection",
                                       "leading-half-selection", "full-caret"])
def test_native_clear_preserves_scalar_and_edit_ownership(kind, key, position):
    result = json.loads(_assert_native_key(kind, key, position, "啁𠯩尾 alpha"))
    expected = ("啁尾 alpha" if key == "Clear" and position.endswith("selection")
                else "啁𠯩尾 alpha")
    assert result == {"value": expected, "clipboard": "甲"}
