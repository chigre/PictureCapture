from random import Random
from types import SimpleNamespace

import pytest

from picture_capture.geometry import reading_order as order
from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.geometry.processing_models import ColumnPath, Geometry
from picture_capture.models import Entry
from picture_capture.persistence.page_sections import PageSection
from picture_capture.runtime import processing_core_runtime as core


@pytest.mark.parametrize("kind", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
def test_native_order_preserves_source_identity_and_hook_path(kind):
    transform = LayoutTransform(kind)
    geom = Geometry([10, 45], [25, 30], 0, 120, [
        ColumnPath([(0, 10), (50, 15), (120, 5)]),
        ColumnPath([(0, 45), (50, 40), (120, 48)]),
    ], transform, (120, 120))
    rng = Random(65)
    points = [(40, 40), (40, 40), (35, 10), (75, 20), (80, 40), (-3, 45)]
    points += [(rng.randrange(120), rng.randrange(120)) for _ in range(200)]
    entries = [Entry(str(i), *geom.canonical_to_source(*p)) for i, p in enumerate(points)]
    sections = [PageSection(10, 35), PageSection(50, 90)]
    def source_column(x, g, y):
        return order.column_index_for_click(x, g, y)
    for native, leaf in ((core.sort_entries_reading_order, order.sort_entries_reading_order),
                         (core.sort_entries_column_y, order.sort_entries_column_y)):
        result = native(entries, geom, sections)
        reference = leaf(entries, geom, sections, column_fn=source_column)
        assert list(map(id, result)) == list(map(id, reference))
        assert result.index(entries[0]) < result.index(entries[1])


@pytest.mark.parametrize("owner", [core, order])
def test_processing_facade_respects_live_column_patch(owner, monkeypatch):
    rows = [Entry("left", 2, 3), Entry("right", 20, 4)]
    geo = Geometry([0, 10], [8, 25], 0, 50, [])
    seen = []

    def override(x, g, y):
        seen.append((x, g, y))
        return -x

    monkeypatch.setattr(owner, "column_index_for_click", override)
    assert core.sort_entries_reading_order(rows, geo) == rows[::-1]
    assert seen == [(2, geo, 3), (20, geo, 4)]


def test_custom_geometry_keeps_its_two_historical_conversion_calls():
    coords = []
    def conversion(x, y):
        coords.append((x, y))
        return x, y
    geo = SimpleNamespace(
        top=0, bottom=50, column_starts=[], column_paths=[],
        source_to_canonical=conversion,
    )
    entry = Entry("word", 20, 11)
    assert order.entry_reading_order_key(entry, geo) == (0, 0, 11, 20)
    assert coords == [(20, 11), (20, 11)]
