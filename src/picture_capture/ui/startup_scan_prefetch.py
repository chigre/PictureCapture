"""One bounded, read-only scan decode overlapped with saved-session UI build.

Only an exact saved filename is speculative. The ordinary project worker
still selects the authoritative page, observes all sidecars, and verifies
both the original file identity and complete compressed bytes before taking
ownership. No Tk objects, project recovery, migration or writes occur here.
"""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import stat
from threading import Event, Lock, Thread
import tkinter as tk

from PIL import Image

from ..models import ProjectState, native_project_restore_eligible
from ..preprocess.image_metadata_status import image_dpi
from ..preprocess.page_pixels import (
    decoder_has_normalized_gray_pixels, normalize_owned_decoder_rgb, normalize_page_rgb,
)
from ..runtime.source_file_stamp import source_file_stamp
from .page_load_freshness import decode_observed_source
from .startup_review_seed import (
    StartupScanCapture, _MAX_COMPRESSED, _MAX_PIXELS, native_review_seed_eligible,
)

_OWNER = "_pc_startup_scan_prefetch"
# An unexpectedly slow optional read may not add an unbounded second wait
# to ordinary restoration. A canceled daemon disposes its eventual result.
_WAIT_SECONDS = 0.15


@contextmanager
def _open_regular_scan(page):
    # Reject a special file even if it replaces the saved path between the
    # preliminary stat and open; POSIX nonblocking open avoids FIFO hangs.
    if not stat.S_ISREG(page.stat().st_mode):
        raise OSError("Not a regular saved scan")
    fd = os.open(page, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("Not a regular saved scan")
        source = os.fdopen(fd, "rb")
        fd = None
        with source:
            yield source
    finally:
        if fd is not None:
            os.close(fd)


def _release(value):
    if value is not None:
        _, capture, image, _, _ = value
        try:
            capture.close()
        finally:
            image.close()


class StartupScanPrefetch:
    """Transfer at most one private native decode; cancellation never waits."""

    def __init__(self, page):
        self.page = page
        self._lock = Lock()
        self._finished = Event()
        self._closed = False
        self._value = None
        Thread(target=self._run, name="PictureCapture-startup-scan", daemon=True).start()

    def _active(self):
        with self._lock:
            return not self._closed

    def _decode(self):
        capture = image = None
        transferred = False
        try:
            if not self._active():
                return None
            with _open_regular_scan(self.page) as source:
                expected = ((str(self.page), *source_file_stamp(source)),)
                capture = StartupScanCapture(
                    self.page, expected, Image.open, normalize_page_rgb, enabled=True,
                )
                if not capture.enabled:
                    return None
                decoded = decode_observed_source(
                    source, self.page, expected, open_image=capture.open,
                    normalize=lambda opened: capture.normalize(
                        opened, normalize_owned=normalize_owned_decoder_rgb,
                        normalize_rgb=normalize_page_rgb,
                    ),
                    dpi=image_dpi,
                    grayscale=lambda opened: decoder_has_normalized_gray_pixels(opened, normalize_page_rgb),
                    # The one-shot capture proves native format/single frame
                    # and compressed size. Use the smaller RGB budget even
                    # for gray scans: this optional decoder may overlap a
                    # normal fallback after a bounded wait expires.
                    accept=lambda opened: (capture.digest is not None
                                           and opened.width * opened.height <= _MAX_PIXELS),
                    should_continue=self._active,
                )
                if decoded is None:
                    return None
                image, dpi, grayscale = decoded
            transferred = True
            return expected[0], capture, image, dpi, grayscale
        finally:
            if not transferred:
                if capture is not None:
                    capture.close()
                if image is not None:
                    image.close()

    def _run(self):
        value = None
        try:
            value = self._decode()
        except Exception:
            # Speculation is optional; the ordinary loader owns real errors.
            # Even a decoder-specific exception is a miss here, not a
            # background thread exception or a substitute load diagnosis.
            pass
        finally:
            with self._lock:
                if not self._closed:
                    self._value, value = value, None
            try:
                _release(value)
            finally:
                self._finished.set()

    def close(self):
        with self._lock:
            self._closed = True
            value, self._value = self._value, None
        self._finished.set()
        _release(value)

    def take(self, page, expected):
        if (page != self.page or not isinstance(expected, tuple) or not expected
                or not isinstance(expected[0], tuple) or len(expected[0]) != 6
                or not self._finished.wait(_WAIT_SECONDS)):
            self.close()
            return None
        with self._lock:
            value, self._value = self._value, None
            self._closed = True
        if value is None:
            return None
        transferred = False
        try:
            stamp, capture, image, dpi, grayscale = value
            if stamp != expected[0]:
                return None
            # Reverify the actual compressed bytes, not just stat identity.
            # The read is bounded to the same seed budget; no second decode.
            with _open_regular_scan(page) as source:
                if (str(page), *source_file_stamp(source)) != stamp:
                    return None
                data = source.read(_MAX_COMPRESSED + 1)
                if (len(data) != stamp[3] or len(data) > _MAX_COMPRESSED
                        or (str(page), *source_file_stamp(source)) != stamp
                        or sha256(data).digest() != capture.digest):
                    return None
            transferred = True
            return capture, image, dpi, grayscale
        except (OSError, RuntimeError, ValueError, TypeError, MemoryError):
            return None
        finally:
            if not transferred:
                _release(value)


def launch_startup_scan_prefetch(app, state, *, image_module=Image):
    """Start after reading saved metadata, before constructing the workspace."""
    if (image_module is not Image or not isinstance(app, tk.Tk) or not isinstance(state, dict)
            or not native_project_restore_eligible(ProjectState)):
        return
    root_text, name = state.get("last_project"), state.get("last_page")
    if (type(root_text) is not str or type(name) is not str or not name
            or "/" in name or "\\" in name or name in {".", ".."}):
        return
    try:
        # Saved native sessions store absolute roots. Avoid even a user-home
        # lookup on the Tk startup thread; legacy tilde/relative roots restore
        # through the ordinary session controller instead.
        root = Path(root_text)
        page = root / name
        if (not root.is_absolute() or page.name != name
                or page.suffix.lower() not in {".png", ".jpg", ".jpeg"}):
            return
        vars(app)[_OWNER] = StartupScanPrefetch(page)
    except (OSError, RuntimeError, ValueError, TypeError, MemoryError):
        pass


def detach_startup_scan_prefetch(app, root, *, eligible, project_type, open_image, normalize):
    """Hand speculative ownership to the one actual project-load worker."""
    prefetch = vars(app).pop(_OWNER, None)
    if prefetch is not None and (not eligible or prefetch.page.parent != root
                                  or not native_project_restore_eligible(project_type)
                                  or not native_review_seed_eligible(open_image, normalize)):
        prefetch.close()
        return None
    return prefetch


def clear_startup_scan_prefetch(app):
    prefetch = vars(app).pop(_OWNER, None)
    if prefetch is not None:
        prefetch.close()


@contextmanager
def startup_scan_prefetch_guard(app, state, *, image_module=Image):
    """Cancel speculative ownership if any remaining UI initialization fails."""
    try:
        launch_startup_scan_prefetch(app, state, image_module=image_module)
        yield
    except BaseException:
        clear_startup_scan_prefetch(app)
        raise
