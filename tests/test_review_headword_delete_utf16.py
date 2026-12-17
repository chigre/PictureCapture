import os
import subprocess
import sys

import pytest

from picture_capture.ui.widgets.headword_delete import (
    _scalar_delete_span, _utf16_offsets,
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


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize(("key", "before_pair"), [("Delete", True), ("BackSpace", False)])
def test_native_key_removes_complete_supplementary_character(vertical, key, before_pair):
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        pytest.skip("Tk display unavailable")
    # Use a fresh interpreter: unrelated test modules and teardown of old Tk
    # roots can change process-wide Tcl state before a native key is sent.
    script = r"""
import faulthandler
import sys
# Keep the existing 30-second parent timeout; show the native call where
# an intermittent runner stall occurs rather than hiding it with a retry.
faulthandler.dump_traceback_later(20, exit=False)
import tkinter as tk
from picture_capture.ui.widgets.headword_delete import bind_headword_keyboard
from picture_capture.ui.widgets.vertical_word import VerticalWordText

vertical, key, before_pair = sys.argv[1:]
root = tk.Tk()
try:
    variable = tk.StringVar(root, value="詞𠀋尾")
    if vertical == "True":
        widget = VerticalWordText(root, height=1)
        widget.insert(0, variable.get())
        length = int(widget.index("end-1c").split(".")[1])
    else:
        widget = tk.Entry(root, textvariable=variable)
        length = widget.index("end")
    widget.pack()
    seen = []
    bind_headword_keyboard(widget, lambda event: seen.append(event.keysym))
    cursor = 1 if before_pair == "True" else (3 if length == 4 else 2)
    widget.icursor(cursor)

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
    assert widget.get() == "詞尾", ascii(widget.get())
finally:
    root.destroy()
    faulthandler.cancel_dump_traceback_later()
"""
    try:
        result = subprocess.run(
            [sys.executable, "-c", script, str(vertical), key, str(before_pair)],
            capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        # TimeoutExpired carries bytes even with text=True. Preserve the
        # traceback in pytest output and still fail the original contract.
        detail = (exc.stderr or b"").decode("utf-8", errors="replace")
        pytest.fail(f"Native Tk key test exceeded 30 seconds:\n{detail}", pytrace=False)
    assert result.returncode == 0, result.stdout + result.stderr
