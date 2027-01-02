"""Actual X11 PRIMARY editing must respect app ownership and Unicode scalars."""
from __future__ import annotations

import tkinter as tk

import pytest

from picture_capture.ui.widgets.headword_delete import bind_headword_keyboard
from picture_capture.ui.widgets.vertical_word import VerticalWordText


@pytest.mark.parametrize("target_kind", ["entry", "vertical"])
@pytest.mark.parametrize("blocked", [False, True])
@pytest.mark.parametrize("source_mark", ["full", "leading", "trailing"])
def test_primary_paste_uses_owned_logical_selection_and_target_guard(
    create_native_tk, target_kind, blocked, source_mark,
):
    root = create_native_tk()
    try:
        if root.tk.call("tk", "windowingsystem") != "x11":
            pytest.skip("X11 PRIMARY selection is specific to the X11 window system")
        source = tk.Entry(root)
        target = (tk.Entry(root) if target_kind == "entry"
                  else VerticalWordText(root, height=2, exportselection=False))
        source.pack()
        target.pack()
        guards = []
        bind_headword_keyboard(source, lambda _event: None, clipboard_guard=lambda _event: None)
        bind_headword_keyboard(target, lambda _event: None,
                               clipboard_guard=lambda _event: guards.append("guard") or
                               ("break" if blocked else None))
        source.insert(0, "啁𠯩尾")
        target.insert(0, "甲乙")
        root.clipboard_clear()
        root.clipboard_append("clipboard sentinel")
        utf16 = int(root.tk.call("string", "length", source.get())) == 4
        first, last = (1, 3) if utf16 else (1, 2)
        if utf16 and source_mark == "leading":
            last = 2
        if utf16 and source_mark == "trailing":
            first = 2
        source.selection_range(first, last)
        root.update_idletasks()
        assert root.selection_own_get(selection="PRIMARY") is source
        # The right side of the short target word is the native end gap.
        x = target.winfo_width() - 3
        target.event_generate("<<PasteSelection>>", x=x, y=5)
        root.update_idletasks()
        assert guards == ["guard"]
        assert target.get() == ("甲乙" if blocked else "甲乙𠯩")
        assert root.clipboard_get() == "clipboard sentinel"
        assert source.get() == "啁𠯩尾"
    finally:
        root.destroy()


@pytest.mark.parametrize("target_kind", ["entry", "vertical"])
def test_primary_paste_snaps_native_click_to_whole_scalar(create_native_tk, target_kind):
    root = create_native_tk()
    try:
        if root.tk.call("tk", "windowingsystem") != "x11":
            pytest.skip("X11 PRIMARY selection is specific to the X11 window system")
        # An unrelated ordinary native PRIMARY owner remains supported.
        source = tk.Entry(root)
        target = (tk.Entry(root) if target_kind == "entry"
                  else VerticalWordText(root, height=2, width=20, exportselection=False))
        source.pack()
        target.pack()
        source.insert(0, "甲")
        source.selection_range(0, 1)
        target.insert(0, "啁𠯩尾")
        bind_headword_keyboard(target, lambda _event: None)
        root.update_idletasks()
        utf16 = int(root.tk.call("string", "length", target.get())) == 4
        if target_kind == "entry":
            command = "tk::EntryClosestGap"
            desired = ("2", "3") if utf16 else ("2",)
        else:
            command = "tk::TextClosestGap"
            desired = ("1.2", "1.3") if utf16 else ("1.2",)
        gaps = {}
        for x in range(target.winfo_width()):
            args = (str(target), x, 5) if target_kind == "vertical" else (str(target), x)
            gaps.setdefault(str(root.tk.call(command, *args)), x)
        # When a native half gap is exposed, choose it rather than the
        # whole-scalar gap. Both must insert following the entire character.
        x = next(gaps[gap] for gap in desired if gap in gaps)
        target.event_generate("<<PasteSelection>>", x=x, y=5)
        root.update_idletasks()
        assert target.get() == "啁𠯩甲尾"
        assert source.get() == "甲"
    finally:
        root.destroy()


@pytest.mark.parametrize("scenario", ["drag", "readonly", "no-primary"])
def test_primary_paste_preserves_native_noop_situations(create_native_tk, scenario):
    root = create_native_tk()
    try:
        if root.tk.call("tk", "windowingsystem") != "x11":
            pytest.skip("X11 PRIMARY selection is specific to the X11 window system")
        source, target = tk.Entry(root), tk.Entry(root)
        source.pack()
        target.pack()
        source.insert(0, "甲")
        target.insert(0, "乙")
        bind_headword_keyboard(target, lambda _event: None)
        root.clipboard_clear()
        root.clipboard_append("clipboard sentinel")
        if scenario != "no-primary":
            source.selection_range(0, 1)
        if scenario == "drag":
            root.setvar("tk_strictMotif", 0)
            root.setvar("tk::Priv(mouseMoved)", 1)
        if scenario == "readonly":
            target.configure(state="readonly")
        root.update_idletasks()
        target.event_generate("<<PasteSelection>>", x=target.winfo_width() - 3, y=5)
        root.update_idletasks()
        assert target.get() == "乙"
        assert root.clipboard_get() == "clipboard sentinel"
    finally:
        root.destroy()


def test_primary_edit_guard_rejects_before_any_native_selection_access():
    """Platform-independent guard contract, including non-X11 CI."""
    class BoundEditor:
        def __init__(self):
            self.callbacks = {}

        def bind(self, name, callback):
            self.callbacks[name] = callback

    calls = []
    editor = BoundEditor()
    event = object()
    bind_headword_keyboard(editor, lambda _event: None,
                           clipboard_guard=lambda value: calls.append(value) or "break")
    # No native Tk interface deliberately exists on this double: reading
    # widget/selection state before ownership approval would raise.
    assert editor.callbacks["<<PasteSelection>>"](event) == "break"
    assert calls == [event]
