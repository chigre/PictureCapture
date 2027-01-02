"""Lightweight filesystem witnesses for ordinary async page preloads."""
from __future__ import annotations

import os
import stat
from pathlib import Path

from ..persistence.project_storage import page_sections_read_path_for_image
from ..runtime.source_file_stamp import duplicate_source_reader, source_file_stamp
from ..runtime.environment import casefold_lookup_scope


def page_load_source_stamp(page, root, *, pdic_path, ppp_read_path, ocr_root, include_ocr=True):
    """Return observed routes and versions, or None if an observation failed.

    Missing sidecars are legitimate; a missing scan or unreadable metadata is
    not. This is a freshness check, not an atomic filesystem snapshot.
    """
    try:
        # Legacy PDIC and PPP can both need case-insensitive lookup in
        # the same large folder. Share only this observation's inventory;
        # the next observation must independently discover new routes.
        with casefold_lookup_scope({}):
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
            if index < 4 and os.name == "nt":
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


def decode_observed_source(source, page, expected, *, open_image, normalize, dpi, grayscale,
                           accept=None, should_continue=None):
    """Decode from an already opened, caller-owned regular source handle."""
    image = None
    changed = "源图在后台加载期间发生变化，请重新加载页面后重试。"
    try:
        if should_continue is not None and not should_continue():
            return None
        before = source_file_stamp(source)
        if should_continue is not None and not should_continue():
            return None
        if expected is not None and expected[0] != (str(Path(page)), *before):
            raise PageSourceChanged(changed)
        with duplicate_source_reader(source) as decoder:
            if should_continue is not None and not should_continue():
                return None
            with open_image(decoder) as opened:
                if should_continue is not None and not should_continue():
                    return None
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


def decode_observed_page(page, expected, *, open_image, normalize, dpi, grayscale, accept=None, should_continue=None):
    """Decode only the source witnessed by the initial page observation.

    A path can briefly resolve to a different scan and then back to the
    original. Bind the file descriptor before giving it to Pillow, and
    retain the original descriptor to detect writes during image decoding.
    No extra compressed-image read or pixel copy is needed. The optional
    should_continue predicate permits cancellation before identity and header
    work; accept remains the decoder-specific header predicate.
    """
    decoded = None
    try:
        if should_continue is not None and not should_continue():
            return None
        with Path(page).open("rb") as source:
            decoded = decode_observed_source(
                source, page, expected, open_image=open_image, normalize=normalize,
                dpi=dpi, grayscale=grayscale, accept=accept, should_continue=should_continue,
            )
        return decoded
    except BaseException:
        # Closing the outer witness can fail after the source helper has
        # returned ownership. Keep the existing failure cleanup boundary.
        if decoded is not None:
            decoded[0].close()
        raise


def read_observed_primary_bytes(path, expected, index, description):
    """Read exactly the primary sidecar witnessed before page preparation."""
    path = Path(path)
    changed = f"{description}文件在后台加载期间变化或无法核验，请重新加载页面后重试。"
    if expected is None or expected[index][0] != str(path):
        raise PageSourceChanged(changed)
    identity = expected[index][1:]
    try:
        source = path.open("rb")
    except FileNotFoundError as error:
        if identity == (None,):
            return None
        raise PageSourceChanged(changed) from error
    with source:
        if source_file_stamp(source) != identity:
            raise PageSourceChanged(changed)
        data = source.read()
        if len(data) != identity[2] or source_file_stamp(source) != identity:
            raise PageSourceChanged(changed)
    return data



def read_observed_pdic_bytes(path, expected):
    return read_observed_primary_bytes(path, expected, 1, "词条")


def read_observed_ppp_bytes(path, expected):
    return read_observed_primary_bytes(path, expected, 2, "PPP")


def read_observed_section_bytes(path, expected):
    return read_observed_primary_bytes(path, expected, 3, "SECTION")
