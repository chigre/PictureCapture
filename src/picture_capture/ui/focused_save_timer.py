"""Single-owner debounce for focused proofreading saves on the Tk thread."""
from __future__ import annotations


def schedule_focused_save_flush(review, delay: int) -> None:
    """Retire old callbacks even when an adapter reuses a timer handle.

    The shared/manual flush and close paths already clear _filter_save_job.
    A deferred callback must own both that handle and this dispatch token
    before it can touch the pending human-edit queue.
    """
    owner = object()
    review._filter_save_timer_owner = owner
    review._filter_save_job = None
    job = None

    def flush():
        if (job is None
                or getattr(review, "_filter_save_timer_owner", None) is not owner
                or getattr(review, "_filter_save_job", None) != job):
            return
        review._filter_save_job = None
        review._flush_focused_changes()

    job = review.after(delay, flush)
    review._filter_save_job = job
