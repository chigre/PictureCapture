"""Bounded overlap of independent saved-session reference and scan reads."""
from __future__ import annotations

from contextlib import contextmanager


@contextmanager
def prepare_restore_words(project_type, root, *, overlap=False):
    """Yield private project state and a completion function.

    Recovery, path selection and settings are synchronous. At most one extra
    read-only worker loads the reference words while the existing project-load
    worker decodes and resizes the scan. Always join it before returning,
    including decode failures. No Tk operations or partial word lists escape.
    """
    if not overlap:
        project = project_type.open(root)
        yield project, lambda: set(project.words)
        return
    from ..models import prepare_project_restore
    project, read_words = prepare_project_restore(project_type, root)
    if read_words is None:
        yield project, lambda: set(project.words)
        return
    if not project.images:
        # Keep the historical read even for an empty project.
        project.words = read_words()
        yield project, lambda: set(project.words)
        return

    from concurrent.futures import ThreadPoolExecutor

    def read_reference():
        words = read_words()
        return words, set(words)

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="PictureCapture-startup-words") as pool:
        future = pool.submit(read_reference)
        def finish():
            words, membership = future.result()
            project.words = words
            return membership
        yield project, finish
