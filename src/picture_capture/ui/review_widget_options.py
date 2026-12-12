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
    changed = {}
    for key, value in options.items():
        try:
            current = cget(key)
        except KeyError:
            # Partial widget adapters may expose only previously written
            # options. An unreadable value is not evidence of equality.
            changed[key] = value
            continue
        if str(current) != str(value):
            changed[key] = value
    if changed:
        widget.configure(**changed)
