"""Bounded CPU reservation for the first ordinary Review editor."""
from __future__ import annotations

from threading import Event
from time import monotonic


_INITIAL_CROP_GRACE_SECONDS = 0.35


def begin_initial_crop_priority(view):
    """Called by Tk just before dispatching the initial crop worker."""
    view._initial_crop_priority = (Event(), monotonic() + _INITIAL_CROP_GRACE_SECONDS)


def release_initial_crop_priority(view):
    """Release a waiting reference worker at a terminal paint/error/close."""
    gate = vars(view).pop("_initial_crop_priority", None)
    if gate is not None:
        gate[0].set()


def wait_initial_crop_priority(gate, cancelled):
    """Worker-only wait; expiry is measured from dispatch, not each reload."""
    if gate is not None:
        ready, deadline = gate
        while not cancelled() and not ready.is_set():
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            ready.wait(min(0.025, remaining))
