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


def cancel_review_after_callbacks(review) -> None:
    """Cancel scheduled callbacks owned by the closing window, not the parent."""
    commands = set(getattr(review, "_tclCommands", ()) or ())
    if not commands:
        return
    for job in review.tk.splitlist(review.tk.call("after", "info")):
        try:
            script, _kind = review.tk.splitlist(review.tk.call("after", "info", job))
            if script in commands:
                review.after_cancel(job)
        except tk.TclError:
            continue


def replace_review_display_crops(review, crops=()) -> None:
    """Transfer the visible-row crop list; close only superseded private pixels."""
    from PIL import Image

    previous = getattr(review, "_review_display_crops", ())
    current = list(crops)
    review._review_display_crops = current
    keep = {id(image) for image in current}
    parent_image = getattr(getattr(review, "parent", None), "image", None)
    owned = {id(image): image for image in previous
             if isinstance(image, Image.Image) and image is not parent_image
             and id(image) not in keep}
    for image in owned.values():
        image.close()


def dispose_closed_review_resources(review) -> None:
    """Drop private Tk handles on the UI thread, even if a worker holds review.

    A destroyed Toplevel can still be in Python cycles (e.g. child.master).
    Releasing traces alone lets a later worker-thread GC finalize its variables
    and images. Do not leave these native handles on the closed owner.
    """
    from tkinter.font import Font
    from PIL import ImageTk

    release_review_window_traces(review)
    replace_review_display_crops(review)
    state = vars(review)
    shared = state.get("focused_page_range_var")
    for name, value in tuple(state.items()):
        if value is shared:
            continue
        if isinstance(value, tk.Variable):
            _release_traces((value,))
            state.pop(name)
        elif isinstance(value, (tk.PhotoImage, ImageTk.PhotoImage, Font)):
            state.pop(name)
    # Collapsible section titles are local StringVars stored inside the
    # section records, not direct attributes or the expanded-state mapping.
    # The closed window can remain reachable from worker callbacks.
    sections = state.get("_review_right_sections")
    if sections is not None:
        _release_traces(section.get("title_var") for section in sections.values()
                        if section.get("title_var") is not shared)
        sections.clear()
    # These containers are private to the review window, not model state.
    for name in ("vars", "simplified_vars", "filter_vars", "digit_map_vars",
                 "review_right_section_expanded"):
        values = state.get(name)
        if values is not None:
            _release_traces(v for v in (values.values() if isinstance(values, dict) else values)
                            if v is not shared)
            values.clear()
    for name in ("thumbnails", "filter_thumbnails"):
        values = state.get(name)
        if values is not None:
            values.clear()
