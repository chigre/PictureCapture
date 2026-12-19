"""Reuse stable Review wheel callbacks for disposable row widgets."""
from __future__ import annotations

from tkinter import Misc


def bind_review_wheel_widgets(review, *widgets, stable_host=None):
    """Install the same widget-local bindings, without registering per-row commands.

    Tk generates the event substitutions and handles a callback's "break".
    The scripts refer only to commands owned by the stable Review rows frame,
    which always outlives its disposable descendants. Leave lightweight
    widget adapters and standalone crop builders on the ordinary binding path.
    """
    cached = getattr(stable_host, "_pc_review_wheel_scripts", ())
    if cached:
        for widget in widgets:
            for sequence, script in cached:
                widget.bind(sequence, script)
        return
    for widget in widgets:
        widget.bind("<MouseWheel>", review.scroll_rows)
        widget.bind("<Button-4>", lambda _event: review.scroll_rows_linux(-1))
        widget.bind("<Button-5>", lambda _event: review.scroll_rows_linux(1))


def initialize_review_wheel_host(review, host):
    """Register the callbacks once, then cache Tk's own binding scripts."""
    bind_review_wheel_widgets(review, host)
    if isinstance(host, Misc):
        sequences = ("<MouseWheel>", "<Button-4>", "<Button-5>")
        scripts = tuple((sequence, host.bind(sequence)) for sequence in sequences)
        if all(script for _, script in scripts):
            host._pc_review_wheel_scripts = scripts
