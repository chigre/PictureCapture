import os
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
    (0, (2, 4), False, (1, 3)), (4, None, False, None),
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
    bind_headword_keyboard(widget, lambda event: seen.append(event.keysym))
    if position == "before":
        cursor = 1
    elif position == "after":
        cursor = 3 if utf16 else 2
    else:
        # Tk 8.6 can split a supplementary character in two logical units.
        # Tk 9 does not have such an index, so use the corresponding scalar.
        cursor = 2 if utf16 or key == "BackSpace" else 1
    widget.icursor(cursor)
    if position == "selection":
        widget.selection_range(1 if not utf16 else 2, 2 if not utf16 else 3)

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
        widget.event_generate("<KeyPress>", keysym=key, when="tail")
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
    assert seen == [key]
    assert widget.get() == word[0] + word[2:], ascii(widget.get())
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
