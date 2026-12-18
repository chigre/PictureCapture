"""Lightweight filesystem witnesses for ordinary async page preloads."""
from __future__ import annotations

import os
import stat
from pathlib import Path

from ..persistence.project_storage import page_sections_read_path_for_image
from ..runtime.source_file_stamp import duplicate_source_reader, source_file_stamp


def page_load_source_stamp(page, root, *, pdic_path, ppp_read_path, ocr_root, include_ocr=True):
    """Return observed routes and versions, or None if an observation failed.

    Missing sidecars are legitimate; a missing scan or unreadable metadata is
    not. This is a freshness check, not an atomic filesystem snapshot.
    """
    try:
        paths = (
            Path(page), Path(pdic_path(page)), Path(ppp_read_path(page)),
            Path(page_sections_read_path_for_image(page)),
        )
        if include_ocr:
            paths += (Path(ocr_root(root)) / f"{page.stem}.json",)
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
            if index == 0 and os.name == "nt":
                # Windows st_ctime is creation time, not change time.
                # Compare the same handle-level witness the decoder uses.
                with path.open("rb") as source:
                    identity = source_file_stamp(source)
            else:
                identity = (info.st_dev, info.st_ino, info.st_size,
                            info.st_mtime_ns, info.st_ctime_ns)
            versions.append((str(path), *identity))
        return tuple(versions)
    except OSError:
        return None



class PageSourceChanged(OSError):
    """The observed page no longer matches its privately decoded source."""


def decode_observed_page(page, expected, *, open_image, normalize, dpi, grayscale, accept=None):
    """Decode only the source witnessed by the initial page observation.

    A path can briefly resolve to a different scan and then back to the
    original. Bind the file descriptor before giving it to Pillow, and
    retain the original descriptor to detect writes during image decoding.
    No extra compressed-image read or pixel copy is needed.
    """
    image = None
    changed = "源图在后台加载期间发生变化，请重新加载页面后重试。"
    try:
        with Path(page).open("rb") as source:
            before = source_file_stamp(source)
            if expected is not None and expected[0] != (str(Path(page)), *before):
                raise PageSourceChanged(changed)
            with duplicate_source_reader(source) as decoder:
                with open_image(decoder) as opened:
                    # Optional neighbor work may reject a scan by decoder
                    # dimensions before allocating its full pixel buffer.
                    if accept is not None and not accept(opened):
                        return None
                    source_dpi = dpi(opened.info)
                    image = normalize(opened)
                    known_gray = grayscale(opened)
            if source_file_stamp(source) != before:
                raise PageSourceChanged(changed)
        return image, source_dpi, known_gray
    except BaseException:
        if image is not None:
            image.close()
        raise
