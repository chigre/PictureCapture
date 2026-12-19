"""Straight-column sorting is a bounded, operation-local optimization."""
from random import Random
from types import SimpleNamespace

import pytest

from picture_capture.geometry import reading_order as owner
from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.geometry.processing_models import ColumnPath, Geometry
from picture_capture.models import Entry
from picture_capture.persistence.page_sections import PageSection
from picture_capture.ui.overlay_layout_helpers import effective_overlay_column_width


def geometry(kind="identity", tracked=False):
    starts = [i * 100 for i in range(12)]
    widths = [80 if i % 2 else 100 for i in range(12)]
    paths = [ColumnPath([(0, x + 3), (400, x + 3), (900, x + 3)])
             for x in starts] if tracked else []
    return Geometry(starts, widths, 0, 1000, paths, LayoutTransform(kind), (1400, 1400))


def rows(g):
    rng = Random(541)
    return [Entry(str(i), *g.canonical_to_source(rng.randrange(-20, 1250), rng.randrange(1200)))
            for i in range(400)]


@pytest.mark.parametrize("kind", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
@pytest.mark.parametrize("tracked", [False, True])
def test_straight_sort_matches_reference_and_retains_identity(kind, tracked):
    g = geometry(kind, tracked)
    entries = rows(g)
    entries.append(Entry("same position", entries[0].x, entries[0].y))
    assert owner._straight_column_lookup(entries, g) is not None
    sections = [PageSection(10, 300), PageSection(350, 900)]
    for sorter in (owner.sort_entries_reading_order, owner.sort_entries_column_y):
        expected = sorter(entries, g, sections,
                          column_fn=lambda *args: owner.column_index_for_click(*args))
        assert [id(e) for e in sorter(entries, g, sections)] == [id(e) for e in expected]


@pytest.mark.parametrize("tracked", [False, True])
def test_straight_lookup_matches_every_boundary_gap_and_tie(tracked):
    g = geometry(tracked=tracked)
    lookup = owner._straight_column_lookup(rows(g), g)
    for v in (-1, 0, 30, 400, 999):
        assert [lookup(u, v) for u in range(-10, 1250)] == [
            owner._column_index_canonical(u, v, g) for u in range(-10, 1250)
        ]


@pytest.mark.parametrize("change", ["overlap", "curve", "empty_path", "small", "custom_row", "custom_width", "patched_method"])
def test_noncanonical_geometry_uses_original_scan(monkeypatch, change):
    g = geometry(tracked=True)
    entries = rows(g)
    if change == "overlap":
        g.column_widths[0] = 101
    elif change == "curve":
        g.column_paths[0].points[1] = (400, 15)
    elif change == "empty_path":
        g.column_paths[0].points = []
    elif change == "small":
        entries = entries[:2]
    elif change == "custom_row":
        entries[0] = SimpleNamespace(x=1, y=2, word="字")
    elif change == "custom_width":
        g.column_widths[0] = 100.5
    else:
        monkeypatch.setattr(ColumnPath, "x_at", lambda self, y: self.points[0][1])
    assert owner._straight_column_lookup(entries, g) is None
    expected = owner.sort_entries_reading_order(entries, g,
                column_fn=lambda *args: owner.column_index_for_click(*args))
    assert [id(e) for e in owner.sort_entries_reading_order(entries,g)] == [id(e) for e in expected]


def test_geometry_edit_between_sorts_never_reuses_previous_lookup():
    g = geometry()
    entries = rows(g)
    first = owner.sort_entries_reading_order(entries, g)
    g.column_starts[1] += 20
    g.column_widths[1] = 60
    expected = owner.sort_entries_reading_order(entries, g,
                column_fn=lambda *args: owner.column_index_for_click(*args))
    assert [id(e) for e in owner.sort_entries_reading_order(entries,g)] == [id(e) for e in expected]
    assert len(first) == len(expected)


@pytest.mark.parametrize("factory", [list, tuple, iter])
def test_overlay_width_uses_same_last_column_cap_and_invalid_index(factory):
    for index, expected in enumerate((80, 100, 90)):
        g = SimpleNamespace(column_widths=factory([80,100,300]))
        assert effective_overlay_column_width(g,index,200) == expected
    with pytest.raises(IndexError):
        effective_overlay_column_width(SimpleNamespace(column_widths=factory([80,100])),2,200)
