"""Explicit ownership of a page decoder's private Pillow buffers.

The asynchronous page controller and project opener create this payload.
The queue dispatcher releases unadopted buffers after delivery or invalidation.
The current main image may have been adopted even if a later Tk callback
raises; never close that image.
"""
from __future__ import annotations

from contextlib import closing
import json

from PIL import Image

from .rgb_resize import resize_rgb_channels, proven_gray_plane, prove_gray_downsample


def read_observed_pdic(path, expected, *, reader=None):
    """Read the native GUI snapshot, retaining explicit alternate I/O seams."""
    from ..io.gui_io import parse_pdic_snapshot, read_pdic
    from .page_load_freshness import read_observed_pdic_bytes

    if reader is not None and reader is not read_pdic:
        # Embedders may supply a non-filesystem reader. Its result still goes
        # through the caller's before/after source observations.
        return reader(path)
    return parse_pdic_snapshot(path, read_observed_pdic_bytes(path, expected))


def read_observed_ppp(path, expected, *, reader=None):
    from ..io.formats import parse_ppp_bytes, read_ppp
    from .page_load_freshness import read_observed_ppp_bytes

    if reader is not None and reader is not read_ppp:
        return reader(path)
    data = read_observed_ppp_bytes(path, expected)
    return [] if data is None else parse_ppp_bytes(data)


def read_observed_sections(page, expected, *, source_size, reader):
    from ..persistence.page_sections import parse_page_sections_bytes, read_page_sections
    from ..persistence.project_storage import page_sections_read_path_for_image
    from .page_load_freshness import read_observed_section_bytes

    if reader is not read_page_sections or expected is None:
        return reader(page)
    data = read_observed_section_bytes(page_sections_read_path_for_image(page), expected)
    return parse_page_sections_bytes(page, data, source_size=source_size)


def prepare_observed_sections(page, expected, *, source_size, reader=None):
    """Stage native SECTION parsing off Tk; alternate readers keep their seam."""
    from ..persistence.page_sections import read_page_sections

    if expected is None or (reader is not None and reader is not read_page_sections):
        return None
    return read_observed_sections(page, expected, source_size=source_size, reader=read_page_sections)


def adopt_observed_sections(payload, page, expected, *, source_size, reader):
    """Reuse only our stamped native payload; the caller still checks freshness."""
    from ..persistence.page_sections import read_page_sections

    if (isinstance(payload, PageLoadPayload) and expected is not None
            and reader is read_page_sections and payload.get("sections") is not None):
        return list(payload["sections"])
    return read_observed_sections(page, expected, source_size=source_size, reader=reader)


def adopt_project_words(project, payload):
    """Transfer the privately prepared membership set, or build a legacy one."""
    if (isinstance(payload, PageLoadPayload)
            and payload.get("project_words_source") is project.words
            and isinstance(payload.get("project_words"), set)):
        return payload["project_words"]
    return set(project.words)


def ocr_mapping_rows(value) -> list[dict]:
    """An optional cache contains JSON arrays of objects, not arbitrary iterables."""
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def read_optional_page_ocr(path, *, json_module=json) -> dict:
    """Read the optional OCR snapshot once; a malformed cache is a miss."""
    try:
        loaded = json_module.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    for field in ("review_candidates", "final_entries"):
        if field in loaded:
            loaded[field] = ocr_mapping_rows(loaded[field])
    return loaded




def prepare_page_display(image, size, appearance_mode, *, theme, resampling, grayscale=False, probe_gray_rgb=False, gray_plane=None):
    """Return an owned display buffer; never close the source page.

    Both initial project opening and async navigation use this path. A
    light-mode theme may return the resized buffer itself. A replacement
    or failed theme must release that intermediate exactly once.
    """
    # A single exact proof serves both native light reduction and dark LUT.
    # A failed proof must not be repeated by the lower-level resizer.
    if probe_gray_rgb and not grayscale:
        grayscale = prove_gray_downsample(image, size, resampling, probe_min_pixels=8_000_000)
    if (grayscale and type(image) is Image.Image and image.mode == "RGB"
            and "transparency" not in image.info
            and resampling == Image.Resampling.LANCZOS
            and size[0] <= image.width and size[1] <= image.height):
        from .appearance import (
            _dark_grayscale_display_image, normalize_appearance_mode, themed_display_image,
        )

        if theme is themed_display_image and normalize_appearance_mode(appearance_mode) == "dark":
            # The canonical decoder or full pixel proof established equal bands. Apply the
            # exact dark LUT after one-channel downsampling, avoiding an
            # intermediate RGB expansion and HSV split/composite/merge.
            with proven_gray_plane(image, gray_plane) as gray:
                if gray.size == size:
                    return _dark_grayscale_display_image(gray)
                with closing(gray.resize(size, resampling)) as reduced:
                    return _dark_grayscale_display_image(reduced)

    resized = resize_rgb_channels(
        image, size, resampling, grayscale=grayscale,
        gray_plane=gray_plane,
    )
    display = None
    try:
        display = theme(resized, appearance_mode)
        return display
    finally:
        if resized is not image and resized is not display:
            resized.close()


class PageLoadPayload(dict):
    """Dict-compatible result; only image/display_image are owned here."""

    def release_unadopted(self, current_image=None) -> None:
        if getattr(self, "_released", False):
            return
        self._released = True
        seed = self.pop("startup_review_seed", None)
        if seed is not None:
            seed.close()
        owned = {id(image): image for image in
                 (self.get("image"), self.get("display_image"))
                 if isinstance(image, Image.Image) and image is not current_image}
        for image in owned.values():
            image.close()



def release_page_worker_result(key, result, current_image=None) -> None:
    """Recognize only the two built-in result shapes; leave injected data alone."""
    if key == "page-load":
        payload = result
    elif key == "project-load" and isinstance(result, tuple) and len(result) == 5:
        payload = result[2]
    else:
        return
    if isinstance(payload, PageLoadPayload):
        payload.release_unadopted(current_image)
