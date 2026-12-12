"""Avoid reapplying unchanged review widget presentation options."""
from __future__ import annotations


def configure_review_options(widget, **options) -> None:
    """Compare live Tk values, not a cached theme or row identity.

    Only use for independent presentation options; never for textvariable,
    commands, validation, state changes or other behavioural configuration.
    """
    cget = getattr(widget, "cget", None)
    if not callable(cget):
        widget.configure(**options)
        return
    changed = {
        key: value for key, value in options.items()
        if str(cget(key)) != str(value)
    }
    if changed:
        widget.configure(**changed)
