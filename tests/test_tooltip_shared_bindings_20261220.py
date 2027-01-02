"""Native shared tooltip callbacks retain binding order and widget ownership."""
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.ui.tooltip_bindings import bind_tooltip_events


def test_alternate_tooltip_adapter_keeps_three_additive_bindings():
    calls = []
    show, hide = object(), object()
    widget = SimpleNamespace(bind=lambda *args, **kw: calls.append((args, kw)))
    bind_tooltip_events(widget, show, hide)
    assert calls == [
        (("<Enter>", show), {"add": "+"}),
        (("<Leave>", hide), {"add": "+"}),
        (("<Destroy>", hide), {"add": "+"}),
    ]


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


def test_many_tooltips_register_one_command_and_destroy_correct_owner(root):
    widgets = [ttk.Button(root) for _ in range(20)]
    calls = []
    before = set(root._tclCommands or ())
    for i, widget in enumerate(widgets):
        bind_tooltip_events(widget, lambda i=i: calls.append(("show", i)),
                            lambda i=i: calls.append(("hide", i)))
    assert set(root._tclCommands or ()) - before == {root._pc_tooltip_command}
    assert all(not widget._tclCommands for widget in widgets)
    for widget in widgets:
        widget.pack()
    root.update()
    calls.clear()
    widgets[3].event_generate("<Enter>")
    widgets[3].event_generate("<Leave>")
    widgets[7].destroy()
    assert calls == [("show", 3), ("hide", 3), ("hide", 7)]


def test_repeated_tooltips_preserve_interleaved_instance_bindings(root):
    widget = ttk.Button(root)
    widget.pack()
    root.update()
    calls = []
    widget.bind("<Enter>", lambda e: calls.append("before"), add="+")
    bind_tooltip_events(widget, lambda: calls.append("tip1"), lambda: None)
    widget.bind("<Enter>", lambda e: calls.append("between"), add="+")
    bind_tooltip_events(widget, lambda: calls.append("tip2"), lambda: None)
    widget.bind("<Enter>", lambda e: calls.append("after"), add="+")
    widget.event_generate("<Enter>")
    assert calls == ["before", "tip1", "between", "tip2", "after"]


def test_shared_tooltip_scripts_keep_all_native_events(root):
    widget = ttk.Button(root)
    bind_tooltip_events(widget, lambda: None, lambda: None)
    command = root._pc_tooltip_command
    for sequence, action in (("<Enter>", "show"), ("<Leave>", "hide"), ("<Destroy>", "hide")):
        assert f"{command} %W {action} 0" in widget.bind(sequence)
