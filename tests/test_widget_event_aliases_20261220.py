"""Real Tk alias bindings share a command without changing event semantics."""
import tkinter as tk
from types import SimpleNamespace

import pytest
from picture_capture.ui.widgets.event_aliases import bind_event_aliases


def test_alternate_widget_keeps_each_bind_call():
    calls = []
    widget = SimpleNamespace(bind=lambda *args: calls.append(args))
    callback = object()
    bind_event_aliases(widget, ("<Return>", "<Tab>"), callback)
    assert calls == [("<Return>", callback), ("<Tab>", callback)]
    bind_event_aliases(widget, (), callback)
    assert len(calls) == 2


def test_native_aliases_keep_event_substitution_break_and_widget_lifetime():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    try:
        entry = tk.Entry(root)
        entry.pack()
        root.update()
        before = set(entry._tclCommands or ())
        events = []
        tag = "PCAliasTest"
        entry.bindtags((*entry.bindtags()[:1], tag, *entry.bindtags()[1:]))
        root.bind_class(tag, "<<Cut>>", lambda e: events.append("class"))
        root.bind_class(tag, "<<Paste>>", lambda e: events.append("class"))
        bind_event_aliases(entry, ("<<Cut>>", "<<Paste>>"),
                           lambda e: events.append(e.widget) or "break")
        commands = set(entry._tclCommands or ()) - before
        assert len(commands) == 1
        assert entry.bind("<<Cut>>") == entry.bind("<<Paste>>")
        entry.event_generate("<<Cut>>")
        entry.event_generate("<<Paste>>")
        assert events == [entry, entry]
        entry.destroy()
        for command in commands:
            assert not root.tk.call("info", "commands", command)
    finally:
        root.destroy()


def test_native_three_aliases_and_single_alias_keep_exact_scripts():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    try:
        entry = tk.Entry(root)
        events = []
        sequences = ("<<PCFirst>>", "<<PCSecond>>", "<<PCThird>>")
        before = set(entry._tclCommands or ())
        bind_event_aliases(entry, sequences, lambda e: events.append(e.widget) or "break")
        assert len(set(entry._tclCommands or ()) - before) == 1
        assert len({entry.bind(sequence) for sequence in sequences}) == 1
        bind_event_aliases(entry, ("<<PCSingle>>",), lambda e: events.append(e.widget))
        assert entry.bind("<<PCSingle>>")
        entry.pack()
        root.update()
        for sequence in (*sequences, "<<PCSingle>>"):
            entry.event_generate(sequence)
        assert events == [entry] * 4
    finally:
        root.destroy()
