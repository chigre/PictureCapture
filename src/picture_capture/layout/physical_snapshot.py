"""Per-page private physical Layout snapshots, separate from mutable final roles.

Only identical opaque RGB pixels, full settings, page number, and native
primitive composition are eligible. Each consumer gets its own mutable graph
(including line patches and mode/line alias relationships). No global cache
or trace replay is altered.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from ..preprocess.pixel_witness import rgb_pixel_key


@dataclass
class _Scope:
    factory: Any = None
    ops: Any = None
    key: Any = None
    snapshot: Any = None


_SCOPE: ContextVar[_Scope | None] = ContextVar("physical_page_snapshot", default=None)


@contextmanager
def physical_snapshot_scope():
    token = _SCOPE.set(_Scope())
    try:
        yield
    finally:
        _SCOPE.reset(token)


def native_ops(factory):
    scope = _SCOPE.get()
    if scope is None:
        return factory()
    if scope.factory is not factory:
        scope.factory = factory
        scope.ops = factory()
        scope.key = scope.snapshot = None
    return scope.ops


def physical_snapshot_key(image, settings, index, ops):
    scope = _SCOPE.get()
    if scope is None or scope.ops is not ops:
        return None
    try:
        pixels = rgb_pixel_key(image)
        if pixels is None:
            return None
        # The physical primitives do not consume denoise provenance metadata;
        # the actual cleaned pixels are always hashed. All remaining image
        # metadata and settings must agree.
        info = {k: v for k, v in image.info.items()
                if k not in {"analysis_denoise_profile", "_picture_capture_analysis_strength"}}
        return (pixels, repr(info), repr(settings), int(index), id(ops))
    except Exception:
        return None


def read_physical_snapshot(key):
    scope = _SCOPE.get()
    if scope is None or key is None or key != scope.key:
        return None
    try:
        return deepcopy(scope.snapshot)
    except Exception:
        # Optional reuse must not make an otherwise valid export fail.
        scope.key = scope.snapshot = None
        return None


def remember_physical_snapshot(key, result):
    scope = _SCOPE.get()
    if scope is not None and key is not None:
        try:
            snapshot = deepcopy(result)
        except Exception:
            scope.key = scope.snapshot = None
        else:
            scope.key, scope.snapshot = key, snapshot
