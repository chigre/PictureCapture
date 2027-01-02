"""Popup wheel callbacks preserve widget/class ordering with bounded registration."""
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.ui.workspace_tools import _bind_shared_popup_wheel


@pytest.fixture
def root():
    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    try:
        yield window
    finally:
        window.destroy()


def test_popup_wheel_shares_three_scripts_and_preserves_instance_order(root):
    popup = ttk.Frame(root)
    popup.pack()
    widgets = [ttk.Combobox(popup, values=("a", "b")) for _ in range(20)]
    for widget in widgets:
        widget.pack()
    events = []
    target = widgets[0]
    target.bind("<MouseWheel>", lambda event: events.append(("instance", event.widget)))
    old_tags = {widget: widget.bindtags() for widget in widgets}
    old_commands = set(root._tclCommands or ())
    tag = _bind_shared_popup_wheel(popup, (
        ("<MouseWheel>", lambda event: events.append(("shared", event.widget)) or "break"),
        ("<Button-4>", lambda event: "break"),
        ("<Button-5>", lambda event: "break"),
    ))
    new_commands = set(root._tclCommands or ()) - old_commands
    assert len(new_commands) == 3
    for widget in widgets:
        tags = old_tags[widget]
        assert widget.bindtags() == (tags[0], tag, *tags[1:])
        assert not widget.bind("<Button-4>")
    root.update()
    target.event_generate("<MouseWheel>", delta=120)
    assert events == [("instance", target), ("shared", target)]
    popup.destroy()
    assert not root.bind_class(tag, "<MouseWheel>")
    assert not new_commands.intersection(root._tclCommands or ())


def test_popup_wheel_does_not_override_instance_break(root):
    popup = ttk.Frame(root)
    target = ttk.Entry(popup)
    popup.pack()
    target.pack()
    calls = []
    target.bind("<MouseWheel>", lambda event: "break")
    _bind_shared_popup_wheel(popup, (("<MouseWheel>", lambda event: calls.append(event)),))
    root.update()
    target.event_generate("<MouseWheel>", delta=120)
    assert not calls
