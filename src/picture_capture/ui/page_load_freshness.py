"""Lightweight filesystem witnesses for ordinary async page preloads."""
from __future__ import annotations

import stat
from pathlib import Path

from ..persistence.project_storage import page_sections_read_path_for_image


def page_load_source_stamp(page, root, *, pdic_path, ppp_read_path, ocr_root):
    """Return observed routes and versions, or None if an observation failed.

    Missing sidecars are legitimate; a missing scan or unreadable metadata is
    not. This is a freshness check, not an atomic filesystem snapshot.
    """
    try:
        paths = (
            Path(page), Path(pdic_path(page)), Path(ppp_read_path(page)),
            Path(page_sections_read_path_for_image(page)),
            Path(ocr_root(root)) / f"{page.stem}.json",
        )
        versions = []
        for index, path in enumerate(paths):
            try:
                info = path.stat()
            except FileNotFoundError:
                if index == 0:
                    return None
                versions.append((str(path), None))
                continue
            if not stat.S_ISREG(info.st_mode):
                return None
            versions.append((str(path), info.st_dev, info.st_ino, info.st_size,
                             info.st_mtime_ns, info.st_ctime_ns))
        return tuple(versions)
    except OSError:
        return None
