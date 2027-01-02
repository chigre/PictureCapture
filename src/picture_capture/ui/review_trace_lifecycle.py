"""Release Tcl callbacks owned by discarded ReviewWindow editors.

Destroying widgets does not remove Python commands registered by StringVar
traces. Those commands can keep the review, its crops and old project alive.
Only exclusively review-owned variables may be passed to these helpers.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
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


def release_discarded_review_render(result) -> None:
    """Close private crop pixels whose generation never reached a Tk owner."""
    from PIL.Image import Image

    if isinstance(result, Image):
        result.close()  # independent row-height crop
    elif isinstance(result, tuple) and len(result) == 3 and isinstance(result[0], list):
        # Full rendering owns an independent list of crops. This is called
        # only if the generation handler was never invoked, so none can
        # have been adopted by the visible Review window.
        for crop in {id(item): item for item in result[0] if isinstance(item, Image)}.values():
            crop.close()


@dataclass
class _CropDelivery:
    review: object
    crops: list
    offered: bool = False
    entered: bool = False
    adopted: bool = False


_crop_delivery = ContextVar("review_crop_delivery", default=None)


class _ProvenGrayReviewCrops(list):
    """A private worker delivery of RGB crops from an exact gray source."""


def native_gray_review_crops(crops):
    """Carry gray provenance only for wholly native, opaque RGB outputs.

    The caller has proved the source and native resampling path; this
    shape check rejects a noncanonical output. This list is private until
    the existing delivery/owner witness accepts it.
    """
    from PIL.Image import Image

    if all(type(crop) is Image and crop.mode == "RGB"
           and "transparency" not in crop.info for crop in crops):
        return _ProvenGrayReviewCrops(crops)
    return crops


def review_delivery_proves_gray(review, index, crop):
    """Only trust the exact adopted crop during its own synchronous paint.

    A borrowed list, another view, old delivery, later theme repaint or a
    row-height replacement has no proof. Do not persist crop provenance or
    retain additional Pillow objects after the delivery callback.
    """
    delivery = _crop_delivery.get()
    return (delivery is not None and delivery.review is review
            and delivery.adopted and type(delivery.crops) is _ProvenGrayReviewCrops
            and 0 <= index < len(delivery.crops)
            and delivery.crops[index] is crop)


@contextmanager
def owned_review_crop_delivery(review, crops):
    """Release private worker pixels if the native renderer refuses adoption.

    Public render_rows callers can supply borrowed pixels, and alternate
    renderers can retain their argument without using the native display
    list. Neither is implicitly owned by this protocol. Nested deliveries
    have independent witnesses; nothing persists beyond the callback.
    """
    delivery = _CropDelivery(review, crops)
    token = _crop_delivery.set(delivery)
    try:
        yield delivery
    finally:
        _crop_delivery.reset(token)
        if not delivery.offered or (delivery.entered and not delivery.adopted):
            release_discarded_review_render((crops, None, None))


def note_review_crop_delivery(review, crops, *, adopted=False):
    delivery = _crop_delivery.get()
    if delivery is not None and delivery.review is review and delivery.crops is crops:
        delivery.entered = True
        if adopted:
            delivery.adopted = True


def dispose_closed_review_resources(review) -> None:
    """Drop private Tk handles on the UI thread, even if a worker holds review.

    A destroyed Toplevel can still be in Python cycles (e.g. child.master).
    Releasing traces alone lets a later worker-thread GC finalize its variables
    and images. Do not leave these native handles on the closed owner.
    """
    from tkinter.font import Font
    from PIL import ImageTk

    release_review_window_traces(review)
    state = vars(review)
    # Display crop lists can contain caller-borrowed Pillow images. Drop the
    # closed window's references, never close a possibly shared pixel core.
    # Prefetch eviction separately closes its explicitly owned payloads.
    for name in ("_review_display_crops", "_review_row_pictures"):
        if name in state:
            state[name] = []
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
    # destroy() removes Tcl commands and the children mappings, but Python
    # child.master still points back to its window. Drop only private widget
    # references after successful close; never touch the parent or shared Tk.
    for name, value in tuple(state.items()):
        if not isinstance(value, tk.BaseWidget) or value is review:
            continue
        owner = value.master
        while isinstance(owner, tk.BaseWidget) and owner is not review:
            owner = owner.master
        if owner is review:
            state.pop(name)
    # These row widget containers are created exclusively by the Review UI.
    for name in ("editors", "editor_frames", "simplified_editors",
                 "simplified_search_buttons", "ocr_result_buttons", "filter_editors"):
        values = state.get(name)
        if values is not None:
            values.clear()
