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
from dataclasses import dataclass, field
from typing import Any

from ..preprocess.pixel_witness import rgb_pixel_key


@dataclass
class _Scope:
    factory: Any = None
    ops: Any = None
    key: Any = None
    snapshot: Any = None
    projections: dict[Any, Any] = field(default_factory=dict)
    projection_estimates: dict[Any, Any] = field(default_factory=dict)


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


def reuse_projection_observation(project, row_ink, width, scale, *, debug=None):
    """Share exact numeric row projection, even when higher-level inputs differ.

    Gap bridging, tall-band splitting and slot recovery depend only on the
    row sums, strip width and scale. Line-X/shape features are NOT shared by
    this key. Keep at most 32 small observations per page, with no image
    retained and no global cache. Replay receives an independent copy of the
    original numeric evidence rather than a second projection.
    """
    scope = _SCOPE.get()
    if scope is None or not 0 < row_ink.size <= 16384:
        return project(row_ink, width, scale, debug=debug)
    key = (project, int(width), float(scale), row_ink.dtype.str, row_ink.tobytes())
    cached = scope.projections.get(key)
    if cached is None:
        evidence = {}
        result = project(row_ink, width, scale, debug=evidence)
        cached = (tuple(result), evidence)
        if len(scope.projections) >= 32:
            scope.projections.pop(next(iter(scope.projections)))
        scope.projections[key] = cached
    rows, evidence = cached
    if debug is not None:
        debug.update(deepcopy(evidence))
    return list(rows)



def reuse_projection_estimate(compute, gray, settings, source_size, resize_scale, *, parameters):
    """Reuse a deterministic projection observation, not a full Layout.

    The caller audits the complete parameter set of its native pure numeric
    estimator. Hash the exact uint8 pixels it actually consumes AFTER resize
    and grayscale conversion. No scan, array or mutable estimate is retained
    by reference. Outside a private physical page scope, nothing is cached.
    """
    scope = _SCOPE.get()
    if (scope is None or gray.ndim != 2 or gray.dtype.str != "|u1"
            or not gray.flags.c_contiguous or not 0 < gray.size <= 3_240_000):
        return compute(gray, settings, source_size, resize_scale)
    from hashlib import sha256
    try:
        key = (compute, tuple(source_size), float(resize_scale), gray.shape,
               sha256(memoryview(gray)).digest(), parameters)
        cached = scope.projection_estimates.get(key)
        if cached is not None:
            return deepcopy(cached)
    except Exception:
        return compute(gray, settings, source_size, resize_scale)
    result = compute(gray, settings, source_size, resize_scale)
    try:
        if len(scope.projection_estimates) >= 8:
            scope.projection_estimates.pop(next(iter(scope.projection_estimates)))
        scope.projection_estimates[key] = deepcopy(result)
    except Exception:
        pass
    return result
