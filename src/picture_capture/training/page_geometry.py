"""Single-call geometry reuse between the v2 and v3 training export layers.

No image or project-global cache is retained. An archived file, page index,
settings, and exact dependency identities must agree before geometry can be
reused. The historical standalone v2 API and injected exporters are unchanged.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

_CAPTURE: ContextVar[list[Any] | None] = ContextVar("training_page_geometry", default=None)


@contextmanager
def capture_page_geometry():
    slot: list[Any] = []
    token = _CAPTURE.set(slot)
    try:
        yield slot
    finally:
        _CAPTURE.reset(token)


def _key(path, settings, index, dependencies):
    try:
        path = Path(path).resolve(strict=True)
        st = path.stat()
    except OSError:
        return None
    return (path, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns,
            repr(settings), int(index), tuple(dependencies))


def capture_geometry_key(path, settings, index, dependencies):
    if _CAPTURE.get() is None:
        return None
    return _key(path, settings, index, dependencies)


def remember_page_geometry(key, path, settings, index, dependencies,
                           effective, geometry, width):
    slot = _CAPTURE.get()
    if slot is not None and key is not None and key == _key(path, settings, index, dependencies):
        slot[:] = [key, (effective, geometry, width)]


def get_page_geometry(slot, path, settings, index, dependencies):
    if len(slot) != 2:
        return None
    key, result = slot
    slot.clear()  # one use, even on mismatch
    return result if key == _key(path, settings, index, dependencies) else None
