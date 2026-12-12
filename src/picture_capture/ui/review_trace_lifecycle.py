"""Release Tcl callbacks owned by discarded ReviewWindow editors.

Destroying widgets does not remove Python commands registered by StringVar
traces. Those commands can keep the review, its crops and old project alive.
Only exclusively review-owned variables may be passed to these helpers.
"""
from __future__ import annotations

import tkinter as tk


def _release_traces(variables) -> None:
    for variable in variables:
        if not isinstance(variable, tk.Variable):
            continue
        try:
            for mode, callback in variable.trace_info():
                variable.trace_remove(mode, callback)
        except tk.TclError:
            # A destroyed interpreter has already released its commands.
            continue


def release_review_row_traces(review) -> None:
    """Disconnect only rows whose widgets have been discarded."""
    for name in ("vars", "simplified_vars", "filter_vars"):
        _release_traces(getattr(review, name, ()))


def release_review_window_traces(review) -> None:
    """Disconnect row and window traces after a successful review close."""
    release_review_row_traces(review)
    _release_traces(getattr(review, "_review_owned_trace_vars", ()))
    review._review_owned_trace_vars = ()
