"""One staged scan per composed training page; never reuse a live project image."""
from __future__ import annotations

from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
from pathlib import Path
import os
from typing import Any

from PIL import Image

from ..preprocess.page_pixels import normalize_page_rgb, normalize_owned_decoder_rgb
from ..preprocess.analysis_snapshot import analysis_snapshot_scope
from ..layout.physical_snapshot import physical_snapshot_scope

_SCOPE: ContextVar[list[Any] | None] = ContextVar("training_staged_pixels", default=None)
_MAX_PIXELS = 32_000_000


def shared_training_page(function):
    """Nested v3/Understanding wrappers share one bounded, exception-safe scope."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        if (os.environ.get("PICTURE_CAPTURE_TRAINING_SHARED_PAGE") == "0"
                or _SCOPE.get() is not None):
            return function(*args, **kwargs)
        slot: list[Any] = []
        token = _SCOPE.set(slot)
        try:
            with analysis_snapshot_scope(), physical_snapshot_scope():
                return function(*args, **kwargs)
        finally:
            _SCOPE.reset(token)
            if slot:
                slot[1].close()
    return wrapped


def _identity(path):
    try:
        resolved = Path(path).resolve(strict=True)
        st = resolved.stat()
        return (resolved, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    except OSError:
        return None


def _copy(image):
    result = image.copy()
    try:
        result.info = deepcopy(image.info)
    except BaseException:
        result.close()
        raise
    return result


def staged_rgb(path, open_image, normalizer):
    """Return an independently owned RGB image with the old decoder contract.

    Only canonical normalization is cached. A changed staged file or injected
    normalizer is decoded independently. At most one private scan is retained.
    """
    slot = _SCOPE.get()
    key = _identity(path) if slot is not None and normalizer is normalize_page_rgb else None
    if key is not None and slot and slot[0] == (key, open_image):
        return _copy(slot[1])
    with open_image(path) as opened:
        # Preserve injected normalizers and decoder patch seams.
        image = (normalize_owned_decoder_rgb(opened, normalizer)
                 if normalizer is normalize_page_rgb else normalizer(opened))
        if image is opened:
            # A custom normalizer may transfer the decoder; detach from the
            # context-managed file while it is still open.
            image = image.copy()
    if (key is None or key != _identity(path) or image.mode != "RGB"
            or image.width * image.height > _MAX_PIXELS):
        return image
    try:
        retained = _copy(image)
    except Exception:
        return image
    if slot:
        slot[1].close()
    slot[:] = [(key, open_image), retained]
    return image
