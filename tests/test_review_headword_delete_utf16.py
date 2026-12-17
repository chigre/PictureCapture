import tkinter as tk
from types import SimpleNamespace

import pytest

from picture_capture.ui.widgets.headword_delete import (
    _scalar_delete_span, _utf16_offsets, bind_headword_keyboard,
)
from picture_capture.ui.widgets.vertical_word import VerticalWordText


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
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display unavailable")
    try:
        variable = tk.StringVar(root, value="詞𠀋尾")
        if vertical:
            widget = VerticalWordText(root, height=1)
            widget.insert(0, variable.get())
            length = int(widget.index("end-1c").split(".")[1])
        else:
            widget = tk.Entry(root, textvariable=variable)
            length = widget.index("end")
        widget.pack()
        seen = []
        bind_headword_keyboard(widget, lambda event: seen.append(event.keysym))
        widget.focus_force()
        cursor = 1 if before_pair else (3 if length == 4 else 2)
        widget.icursor(cursor)
        root.update()
        widget.event_generate("<KeyPress>", keysym=key)
        root.update()
        assert seen == [key]
        assert widget.get() == "詞尾"
    finally:
        root.destroy()
