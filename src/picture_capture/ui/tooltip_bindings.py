"""Shared Tcl/Python command for native tooltip events.

Keep each widget's own additive binding and exact event order, but avoid
registering three separate Python commands for each toolbar/menu control.
"""
from __future__ import annotations

import tkinter as tk

_NATIVE_BIND = tk.Misc.bind
_NATIVE_REGISTER = tk.Misc._register
_EVENTS = (("<Enter>", "show"), ("<Leave>", "hide"), ("<Destroy>", "hide"))


def _dispatch(root, widget_path, action, slot):
    try:
        widget = root.nametowidget(widget_path)
    except (KeyError, tk.TclError):
        return
    callbacks = vars(widget).get("_pc_tooltip_callbacks", ())
    try:
        show, hide = callbacks[int(slot)]
    except (IndexError, ValueError):
        return
    (show if action == "show" else hide)()


def bind_tooltip_events(widget, show, hide, *, tk_module=tk):
    """Preserve injected adapters and the additive instance binding contract."""
    if (tk_module is not tk or not isinstance(widget, tk.Misc)
            or getattr(widget.bind, "__func__", None) is not _NATIVE_BIND
            or getattr(widget._register, "__func__", None) is not _NATIVE_REGISTER):
        widget.bind("<Enter>", show, add="+")
        widget.bind("<Leave>", hide, add="+")
        widget.bind("<Destroy>", hide, add="+")
        return

    root = widget._root()
    command = vars(root).get("_pc_tooltip_command")
    if command is None:
        command = root._register(lambda path, action, slot: _dispatch(root, path, action, slot))
        root._pc_tooltip_command = command

    callbacks = vars(widget).setdefault("_pc_tooltip_callbacks", [])
    slot = len(callbacks)
    callbacks.append((show, hide))
    # Only a Tk-generated command name, fixed action and integral slot enter
    # the binding script. Tk substitutes/quotes %W at dispatch, never the
    # user-supplied tooltip text. '+' appends at the same position as bind(add='+').
    # Batch three native binding operations inside Tcl rather than crossing
    # the Python/Tcl boundary for every event of every startup control.
    # Arguments are Tcl list objects; no widget path or user text is eval'ed.
    widget.tk.call(
        "apply",
        (("widget", "events", "command", "slot"),
         'foreach pair $events { lassign $pair sequence action; bind $widget $sequence "+$command %W $action $slot" }'),
        widget._w, _EVENTS, command, slot,
    )
