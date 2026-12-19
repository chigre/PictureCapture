"""Tk-thread ownership of initial and continuing page inventory callbacks."""
from __future__ import annotations


def schedule_page_metadata_step(view, generation, start, *, delay=None, state=None):
    """Keep the original scheduler cadence; bind callbacks to one dispatch.

    A reused Tcl handle cannot grant ownership of the newer callback. Project,
    generation and directory-cache identity remain independent witnesses.
    """
    project = view.project
    token = object()
    job = None

    def run():
        if (getattr(view, "_page_meta_timer_owner", None) is not token
                or job is None or getattr(view, "_page_meta_job", None) != job):
            return
        view._page_meta_job = None
        view._page_meta_timer_owner = None
        if (getattr(view, "project", None) is not project
                or getattr(view, "_page_meta_generation", None) != generation
                or (state is not None and
                    view.__dict__.get("_page_meta_directory_index") is not state)):
            if state is not None and view.__dict__.get("_page_meta_directory_index") is state:
                view.__dict__.pop("_page_meta_directory_index", None)
            return
        view._refresh_page_metadata_step(generation, start)

    job = view.after_idle(run) if delay is None else view.after(delay, run)
    view._page_meta_timer_owner = token
    view._page_meta_job = job
