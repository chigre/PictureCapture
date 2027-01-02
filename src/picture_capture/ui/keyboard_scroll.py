"""Scoped keyboard scrolling: no bind_all, no editor-navigation takeover."""
from __future__ import annotations

import tkinter as tk

_MODIFIERS = 0x0001 | 0x0004 | 0x0008 | 0x0080
_KEYS = {"Up": (-1, "units"), "Down": (1, "units"),
         "Prior": (-1, "pages"), "Next": (1, "pages")}


def scroll_key(canvas, settings, workspace, key, *, state=0):
    """Dispatch a plain key to the current workspace canvas only."""
    if state & _MODIFIERS or key not in _KEYS:
        return None
    mode = getattr(settings, f"keyboard_scroll_{workspace}_mode", "both")
    direction, kind = _KEYS[key]
    if mode not in ("both", "arrows" if kind == "units" else "pages"):
        return None
    count = int(getattr(settings, "keyboard_scroll_units", 3)) if kind == "units" else 1
    canvas.yview_scroll(direction * max(1, min(10, count)), kind)
    return "break"


def _focus_canvas(canvas, _event=None):
    canvas.focus_set()
    return "break"


def install_canvas_scroll_keys(canvas, settings_provider, *, workspace):
    """Keep callbacks local to their stable Canvas, not the entire app."""
    canvas.configure(takefocus=True)
    for key in _KEYS:
        canvas.bind(f"<KeyPress-{key}>", lambda event, k=key: scroll_key(
            canvas, settings_provider(), workspace, k, state=getattr(event, "state", 0),
        ), add="+")
    # Middle click is a focus-only gesture; ordinary left-click keeps its
    # marker-add/edit behavior. Tab remains available for keyboard-only use.
    canvas.bind("<Button-2>", lambda event: _focus_canvas(canvas, event), add="+")
    if workspace == "review":
        canvas.bind("<Button-1>", lambda _event: canvas.focus_set(), add="+")


def _within(widget, ancestor):
    while widget is not None:
        if widget is ancestor:
            return True
        widget = getattr(widget, "master", None)
    return False


def install_review_page_keys(window, rows, canvas, settings_provider):
    """Page keys work in the row editors without replacing their arrow keys.

    The toplevel binding applies to the proofreading rows only. Reference
    lists, settings panels and text editors outside the rows keep their own
    normal keyboard behavior. One binding per key, not per disposable row.
    """
    def dispatch(event, key):
        widget = getattr(event, "widget", None)
        if widget is canvas or not _within(widget, rows):
            return None
        # Do not interfere with arbitrary multiline text/class controls.
        try:
            if widget.winfo_class() not in {"Entry", "TEntry", "Frame", "TFrame", "Label", "TLabel"}:
                return None
        except (AttributeError, tk.TclError):
            return None
        return scroll_key(canvas, settings_provider(), "review", key,
                          state=getattr(event, "state", 0))
    for key in ("Prior", "Next"):
        window.bind(f"<KeyPress-{key}>", lambda event, k=key: dispatch(event, k), add="+")
    # The row background is usually larger than the exposed canvas area.
    rows.bind("<Button-2>", lambda event: _focus_canvas(canvas, event), add="+")
