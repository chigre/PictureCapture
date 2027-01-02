from __future__ import annotations

"""SECTION-aware column classification and stable dictionary reading order.

Historical processing_core functions inject current facade-patchable operations
at each call; no persisted Entry/Geometry class is moved to this module.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Callable
from typing import Any, TypeAlias
from ..models import Entry
from .processing_models import ColumnPath, Geometry as _ConcreteGeometry
from .layout_transform import LayoutTransform
from ..persistence import page_sections as _page_sections
from ..persistence.page_sections import (
    PageSection, section_index_for_v, normalize_page_sections,
)

# The concrete Geometry class stays in processing_core for pickle and import
# compatibility. Avoid a runtime import cycle in this calculation-only leaf.
Geometry: TypeAlias = Any
_GEOMETRY_TO_CANONICAL = _ConcreteGeometry.source_to_canonical
_LAYOUT_TO_CANONICAL = LayoutTransform.source_to_canonical_point
_GEOMETRY_X_AT = _ConcreteGeometry.x_at
_COLUMN_PATH_X_AT = ColumnPath.x_at


def column_index_for_click(x: int, geometry: Geometry, y: int = 0) -> int:
    """Return the visual column containing a manual click.

    Manual drawing must use each column's full horizontal interval, not the
    nearest column start. If the click is genuinely in a gutter or outside all
    columns, choose the interval boundary nearest to the click.
    """
    return _column_index_canonical(*geometry.source_to_canonical(int(x), int(y)), geometry)


def _column_index_canonical(x: int, canonical_y: int, geometry: Geometry, *, path_x_at=None) -> int:
    if not geometry.column_starts:
        return 0
    best_index = 0
    best_distance = None
    last_index = len(geometry.column_starts) - 1
    for i, nominal_start in enumerate(geometry.column_starts):
        # Use the same Y-dependent path as drawing, OCR and cropping.
        start = (
            int((geometry.x_at if path_x_at is None else path_x_at)(i, int(canonical_y)))
            if i < len(geometry.column_paths)
            else int(nominal_start)
        )
        width = geometry.column_widths[i] if i < len(geometry.column_widths) else 1
        right = start + max(1, int(width))
        if start <= x < right or (i == last_index and x == right):
            return i
        distance = start - x if x < start else x - right
        if best_distance is None or distance < best_distance:
            best_index, best_distance = i, distance
    return best_index


_NATIVE_COLUMN_CLASSIFIER = column_index_for_click
_NATIVE_CANONICAL_CLASSIFIER = _column_index_canonical


def _can_reuse_canonical(geometry: Geometry, column_fn, section_fn, normalize_fn) -> bool:
    # Only rely on purity of the built-in layout. Retain the exact source
    # coordinate callback path for custom geometry and injected operations.
    return (
        column_fn is _NATIVE_COLUMN_CLASSIFIER
        and section_fn is section_index_for_v is _page_sections.section_index_for_v
        and normalize_fn is normalize_page_sections is _page_sections.normalize_page_sections
        and type(geometry) is _ConcreteGeometry
        and _ConcreteGeometry.source_to_canonical is _GEOMETRY_TO_CANONICAL
        and type(geometry.transform) is LayoutTransform
        and LayoutTransform.source_to_canonical_point is _LAYOUT_TO_CANONICAL
    )


def _straight_column_lookup(entries, geometry):
    """Compile nonoverlapping straight intervals for one synchronous sort.

    Never infer straightness from endpoints alone, and never retain a lookup
    after the sort. Curved, overlapping or injected geometry keeps the full
    historical classifier, including its tie order.
    """
    if (type(entries) is not list or len(entries) < 64
            or type(geometry) is not _ConcreteGeometry
            or _ConcreteGeometry.x_at is not _GEOMETRY_X_AT
            or ColumnPath.x_at is not _COLUMN_PATH_X_AT
            or _column_index_canonical is not _NATIVE_CANONICAL_CLASSIFIER):
        return None
    nominal, widths, paths = geometry.column_starts, geometry.column_widths, geometry.column_paths
    if (type(nominal) is not list or type(widths) is not list or type(paths) is not list
            or len(nominal) < 8 or len(widths) != len(nominal) or len(paths) > len(nominal)):
        return None
    if any(type(entry) is not Entry or type(entry.x) is not int or type(entry.y) is not int
           for entry in entries):
        return None
    source_size = geometry.source_size
    if (type(source_size) is not tuple or len(source_size) != 2
            or any(type(n) is not int for n in source_size)):
        return None
    starts, stops = [], []
    for i, start in enumerate(nominal):
        width = widths[i]
        if type(start) is not int or type(width) is not int or width < 1:
            return None
        if i < len(paths):
            path = paths[i]
            if type(path) is not ColumnPath or type(path.points) is not list or not path.points:
                return None
            first = path.points[0]
            if type(first) is not tuple or len(first) != 2 or type(first[1]) is not int:
                return None
            start = first[1]
            # Restrict constant-path interpolation to ordinary pixel values.
            if abs(start) > 2**31:
                return None
            for point in path.points:
                if (type(point) is not tuple or len(point) != 2
                        or type(point[0]) is not int or abs(point[0]) > 2**31
                        or type(point[1]) is not int or point[1] != start):
                    return None
        if stops and start < stops[-1]:
            return None
        starts.append(start)
        stops.append(start + width)
    starts, stops = tuple(starts), tuple(stops)

    def lookup(u, _v):
        index = bisect_right(starts, u) - 1
        if index < 0:
            return 0
        if index == len(starts) - 1 or u < stops[index]:
            return index
        # True gaps choose the nearer boundary; ties keep the earlier column.
        return index if u - stops[index] <= starts[index + 1] - u else index + 1

    return lookup


def _indexed_column_lookup(entries, geometry):
    """Compile strictly ordered native path anchors for one synchronous sort.

    Keep the historical interval classifier and interpolation arithmetic.
    Duplicate, unordered or non-native anchors retain the original scan.
    No index is cached on mutable Geometry or ColumnPath objects.
    """
    if (type(entries) is not list or len(entries) < 64
            or type(geometry) is not _ConcreteGeometry
            or _ConcreteGeometry.x_at is not _GEOMETRY_X_AT
            or ColumnPath.x_at is not _COLUMN_PATH_X_AT
            or _column_index_canonical is not _NATIVE_CANONICAL_CLASSIFIER):
        return None
    nominal, widths, paths = geometry.column_starts, geometry.column_widths, geometry.column_paths
    if (type(paths) is not list or not paths
            or type(nominal) is not list or type(widths) is not list
            or len(paths) > len(nominal)
            or any(type(n) is not int for n in (*nominal, *widths))
            or any(type(path) is not ColumnPath or type(path.points) is not list for path in paths)
            or not any(len(path.points) >= 16 for path in paths)):
        return None
    if any(type(entry) is not Entry or type(entry.x) is not int or type(entry.y) is not int
           for entry in entries):
        return None
    source_size = geometry.source_size
    if (type(source_size) is not tuple or len(source_size) != 2
            or any(type(n) is not int for n in source_size)):
        return None
    indexed = []
    for path in paths:
        points = tuple(path.points)
        levels = []
        for point in points:
            if (type(point) is not tuple or len(point) != 2
                    or type(point[0]) is not int or type(point[1]) is not int
                    or (levels and point[0] <= levels[-1])):
                return None
            levels.append(point[0])
        indexed.append((points, tuple(levels)) if len(points) >= 16 else None)

    def path_x_at(column, y):
        index = indexed[column]
        if index is None:
            return geometry.x_at(column, y)
        points, levels = index
        if y <= levels[0]:
            return points[0][1]
        if y >= levels[-1]:
            return points[-1][1]
        # bisect_left selects the preceding segment at an exact interior
        # anchor, including the historical rounding of its interpolation.
        right = bisect_left(levels, y)
        y0, x0 = points[right - 1]
        y1, x1 = points[right]
        ratio = (y - y0) / (y1 - y0)
        return round(x0 + ratio * (x1 - x0))

    return lambda u, v: _column_index_canonical(u, v, geometry, path_x_at=path_x_at)


def entry_reading_order_key(
    entry: Entry,
    geometry: Geometry,
    page_sections: list[PageSection] | tuple[PageSection, ...] | None = None,
    *,
    column_fn: Callable[[int, Any, int], int] = column_index_for_click,
    section_fn: Callable[..., int] = section_index_for_v,
) -> tuple[int, int, int, int]:
    """Canonical dictionary order: SECTION first, then column, then position."""
    u, v = geometry.source_to_canonical(int(entry.x), int(entry.y))
    column = (_column_index_canonical(u, v, geometry)
              if _can_reuse_canonical(geometry, column_fn, section_fn, normalize_page_sections)
              else column_fn(int(entry.x), geometry, int(entry.y)))
    section = section_fn(v, page_sections, geometry.top, geometry.bottom)
    return (section, column, v, u)


def _section_lookup(effective, geometry, section_fn, normalize_fn):
    """Reuse normalized, non-overlapping intervals only for canonical helpers."""
    if (section_fn is section_index_for_v and normalize_fn is normalize_page_sections
            and section_fn is _page_sections.section_index_for_v
            and normalize_fn is _page_sections.normalize_page_sections):
        starts = tuple(section.top_v for section in effective)
        stops = tuple(section.bottom_v for section in effective)

        def lookup(v):
            value = int(v)
            index = bisect_right(starts, value) - 1
            if index < 0:
                return 0
            if index == len(starts) - 1 or value < stops[index]:
                return index
            # Between two sections, nearest boundary wins; ties choose earlier.
            return index if value - stops[index] <= starts[index + 1] - value else index + 1

        return lookup
    # Preserve injected normalization/classification behavior and call timing.
    return lambda v: section_fn(v, effective, geometry.top, geometry.bottom)


def sort_entries_reading_order(
    entries: list[Entry],
    geometry: Geometry,
    page_sections: list[PageSection] | tuple[PageSection, ...] | None = None,
    *,
    column_fn: Callable[[int, Any, int], int] = column_index_for_click,
    section_fn: Callable[..., int] = section_index_for_v,
    normalize_fn: Callable[..., Any] = normalize_page_sections,
) -> list[Entry]:
    """Return one stable order shared by UI, OCR, filling and cropping."""
    effective = normalize_fn(page_sections, geometry.top, geometry.bottom)
    section_lookup = _section_lookup(effective, geometry, section_fn, normalize_fn)
    reuse_canonical = _can_reuse_canonical(geometry, column_fn, section_fn, normalize_fn)
    column_lookup = (_straight_column_lookup(entries, geometry)
                     or _indexed_column_lookup(entries, geometry)) if reuse_canonical else None

    def key(entry: Entry) -> tuple[int, int, int, int]:
        u, v = geometry.source_to_canonical(int(entry.x), int(entry.y))
        column = (column_lookup(u, v) if column_lookup is not None
                  else _column_index_canonical(u, v, geometry) if reuse_canonical
                  else column_fn(int(entry.x), geometry, int(entry.y)))
        section = section_lookup(v)
        return (section, column, v, u)

    return sorted(entries, key=key)


def sort_entries_column_y(
    entries: list[Entry],
    geometry: Geometry,
    page_sections: list[PageSection] | tuple[PageSection, ...] | None = None,
    *,
    column_fn: Callable[[int, Any, int], int] = column_index_for_click,
    section_fn: Callable[..., int] = section_index_for_v,
    normalize_fn: Callable[..., Any] = normalize_page_sections,
) -> list[Entry]:
    """Stable PDIC repair order: SECTION, visual column, then V; never raw X."""
    effective = normalize_fn(page_sections, geometry.top, geometry.bottom)
    section_lookup = _section_lookup(effective, geometry, section_fn, normalize_fn)
    reuse_canonical = _can_reuse_canonical(geometry, column_fn, section_fn, normalize_fn)
    column_lookup = (_straight_column_lookup(entries, geometry)
                     or _indexed_column_lookup(entries, geometry)) if reuse_canonical else None

    def key(entry: Entry) -> tuple[int, int, int]:
        x, y = int(entry.x), int(entry.y)
        u, v = geometry.source_to_canonical(x, y)
        section = section_lookup(v)
        column = (column_lookup(u, v) if column_lookup is not None
                  else _column_index_canonical(u, v, geometry) if reuse_canonical
                  else column_fn(x, geometry, y))
        return (section, column, v)

    return sorted(entries, key=key)

