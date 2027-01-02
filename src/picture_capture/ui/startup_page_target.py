"""Resolve a saved page target without repeatedly parsing its filename."""
from __future__ import annotations

from pathlib import Path


def startup_page_index(images, target_page, target_index, *, path_type=Path):
    """Preserve first name-or-stem match, then the numeric fallback.

    Compute the requested stem at most once for the native string/path route.
    An injected path factory or unusual target retains per-row evaluation.
    """
    if target_page:
        native = path_type is Path and type(target_page) is str
        stem = None
        for index, page in enumerate(images):
            if page.name == target_page:
                return index
            if native:
                if stem is None:
                    stem = path_type(target_page).stem
                wanted = stem
            else:
                wanted = path_type(target_page).stem
            if page.stem == wanted:
                return index
    try:
        numeric = int(target_index)
        if 0 <= numeric < len(images):
            return numeric
    except (TypeError, ValueError, OverflowError):
        pass
    return 0
