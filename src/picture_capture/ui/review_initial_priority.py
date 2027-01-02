"""Bounded CPU reservation for the first ordinary Review editor."""
from __future__ import annotations

from threading import Event
from time import monotonic


# The four-trial startup diagnostic measured ~0.75 s from Review creation
# to editable rows on a loaded runner. Avoid starting the large reference
# index halfway through first paint; an absolute cap still prevents starvation
# on a failed/slow crop. Successful paint grants a short event-loop turn
# for mapping editors and delivering input before CPU-heavy indexing starts.
_INITIAL_CROP_GRACE_SECONDS = 0.8
_FIRST_EDITOR_SETTLE_MS = 75


def begin_initial_crop_priority(view):
    """Called by Tk just before dispatching the initial crop worker."""
    release_initial_crop_priority(view)
    view._initial_crop_priority = (Event(), monotonic() + _INITIAL_CROP_GRACE_SECONDS)


def release_initial_crop_priority(view):
    """Release a waiting reference worker at a terminal paint/error/close."""
    gate = vars(view).pop("_initial_crop_priority", None)
    if gate is not None:
        gate[0].set()


def finish_initial_crop_priority(view, *, painted):
    """Give successfully mapped editors one short interaction turn.

    A Python-heavy reference index otherwise competes for the GIL as Tk
    drains the first widget-map/focus events. Failure/close still releases
    immediately; the original absolute deadline is never extended.
    """
    gate = vars(view).get("_initial_crop_priority")
    if gate is None:
        return
    if not painted:
        release_initial_crop_priority(view)
        return

    def release():
        # A queued callback may not release a newer review generation.
        if vars(view).get("_initial_crop_priority") is gate:
            release_initial_crop_priority(view)

    remaining = max(0, int((gate[1] - monotonic()) * 1000))
    if remaining <= 0:
        release()
        return
    try:
        view.after(min(_FIRST_EDITOR_SETTLE_MS, remaining), release)
    except Exception:
        release()


def wait_initial_crop_priority(gate, cancelled):
    """Worker-only wait; expiry is measured from dispatch, not each reload."""
    if gate is not None:
        ready, deadline = gate
        while not cancelled() and not ready.is_set():
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            ready.wait(min(0.025, remaining))


def review_foreground_crop_pending(view, worker_active):
    """Reserve optional background capacity for an empty ordinary/focused editor.

    Never prioritize scan/prefetch/save work. Once real editors exist, or the
    direct worker retires, background page inventory resumes normally.
    """
    if (view is None or getattr(view, "_prefetch_closed", False)
            or not callable(worker_active)):
        return False
    if getattr(view, "_filter_rows_active", False):
        return (not getattr(view, "filter_vars", ())
                and worker_active(f"focused-filter-render-{id(view)}"))
    key = getattr(view, "_review_render_worker_key", None)
    return bool(key and not getattr(view, "vars", ()) and worker_active(key))


def schedule_after_first_editor(view, action):
    """Keep optional adjacent decoding out of the first editor paint.

    A later page/render owns its own request. The delayed callback may not
    begin work for a different project, page, or retired review window.
    """
    state = vars(view)
    if state.get("_initial_crop_priority") is None:
        # A later render supersedes any delayed first-page request.
        state.pop("_initial_adjacent_owner", None)
        action()
        return
    parent = view.parent
    project, page, index = parent.project, parent.current_page, parent.current_index
    token = object()
    state["_initial_adjacent_owner"] = token

    def run():
        if state.get("_initial_adjacent_owner") is not token:
            return
        state.pop("_initial_adjacent_owner", None)
        if (getattr(view, "_prefetch_closed", False)
                or getattr(view, "_filter_rows_active", False)
                or parent.project is not project or parent.current_page != page
                or parent.current_index != index):
            return
        action()

    try:
        view.after(100, run)
    except Exception:
        # Optional prefetch is never required for actual navigation.
        if state.get("_initial_adjacent_owner") is token:
            state.pop("_initial_adjacent_owner", None)
