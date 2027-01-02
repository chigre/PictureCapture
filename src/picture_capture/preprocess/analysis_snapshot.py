"""Scoped exact reuse of the shared coordinate-preserving denoise builder."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
import os
from typing import Any

from .pixel_witness import rgb_pixel_key
from .adaptive_denoise import resolve_denoise_strength

_SCOPE: ContextVar[list[Any] | None] = ContextVar("prepared_analysis_snapshot", default=None)
_MAX_PIXELS = 32_000_000


@contextmanager
def analysis_snapshot_scope():
    slot: list[Any] = []
    token = _SCOPE.set(slot)
    try:
        yield
    finally:
        _SCOPE.reset(token)
        if slot:
            slot[1].close()


def _copy(image):
    result = image.copy()
    try:
        result.info = deepcopy(image.info)
    except BaseException:
        result.close()
        raise
    return result


def reuse_analysis_image(function):
    @wraps(function)
    def wrapped(image, settings=None, *, ink_mask=None):
        slot = _SCOPE.get()
        if (slot is None or ink_mask is not None
                or image.width * image.height > _MAX_PIXELS):
            return function(image, settings, ink_mask=ink_mask)
        try:
            pixel_key = rgb_pixel_key(image)
            # Preserve all source metadata, including the existing prepared
            # analysis flag. The actual builder uses resolved strength only.
            key = (pixel_key, repr(image.info), resolve_denoise_strength(settings),
                   os.environ.get("PICTURE_CAPTURE_REUSE_PREPARED_ANALYSIS"))
        except Exception:
            return function(image, settings, ink_mask=ink_mask)
        if pixel_key is None:
            return function(image, settings, ink_mask=ink_mask)
        if slot and slot[0] == key:
            return _copy(slot[1])
        result = function(image, settings, ink_mask=ink_mask)
        try:
            retained = _copy(result)
        except Exception:
            return result
        if slot:
            slot[1].close()
        slot[:] = [key, retained]
        return result
    return wrapped
