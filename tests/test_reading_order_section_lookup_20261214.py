"""Normalized SECTION lookup preserves sorting and injected callback contracts."""
import random
from types import SimpleNamespace

import pytest

from picture_capture.geometry import reading_order as owner
from picture_capture.models import Entry
from picture_capture.persistence.page_sections import PageSection, section_index_for_v


@pytest.mark.parametrize("sorter", [
    owner.sort_entries_reading_order, owner.sort_entries_column_y,
])
def test_section_lookup_matches_original_classification_for_overlaps_gaps_and_ties(sorter):
    rng = random.Random(197)
    for trial in range(80):
        geometry = SimpleNamespace(
            top=rng.randrange(-20, 20), bottom=rng.randrange(-20, 1000),
            column_starts=[0, 100, 200], column_widths=[80,80,80], column_paths=[],
            source_to_canonical=lambda x,y: (y,x) if trial % 2 else (x,y),
        )
        sections = [PageSection(rng.randrange(-100,1000), rng.randrange(-100,1000))
                    for _ in range(rng.randrange(20))]
        entries = [Entry(str(i), rng.randrange(-50,350), rng.randrange(-50,1100))
                   for i in range(40)]
        expected = sorter(entries, geometry, sections,
                          section_fn=lambda *args: section_index_for_v(*args))
        actual = sorter(entries, geometry, sections)
        assert [id(item) for item in actual] == [id(item) for item in expected]


def test_section_lookup_inclusive_boundaries_and_earlier_gap_tie():
    geometry = SimpleNamespace(top=0, bottom=100)
    sections = [PageSection(10,20), PageSection(30,40), PageSection(40,60)]
    lookup = owner._section_lookup(sections, geometry, owner.section_index_for_v,
                                   owner.normalize_page_sections)
    assert [lookup(v) for v in range(-10,111)] == [
        section_index_for_v(v, sections, 0,100) for v in range(-10,111)]
    assert lookup(25) == 0
    assert lookup(40) == 2


@pytest.mark.parametrize("orientation", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
@pytest.mark.parametrize("count", [0, 1, 1000])
def test_repair_sort_reuses_canonical_v_without_changing_stable_order(orientation, count):
    rng = random.Random(77)
    entries = [Entry(str(i), rng.randrange(1000), rng.randrange(1600))
               for i in range(count)]
    if count > 1:
        entries[-1] = Entry("tie", entries[0].x, entries[0].y)

    calls = []

    def transform(x, y):
        calls.append((x, y))
        return {
            "identity": (x, y), "mirror_x": (999 - x, y),
            "rotate_ccw90": (y, 999 - x), "rotate_cw90": (1599 - y, x),
        }[orientation]

    geometry = SimpleNamespace(
        top=0, bottom=1600, column_starts=[0, 300, 600, 900, 1200],
        column_widths=[280] * 5, column_paths=[],
        source_to_canonical=transform,
    )
    sections = [PageSection(0, 400), PageSection(500, 900), PageSection(950, 1600)]
    effective = owner.normalize_page_sections(sections, geometry.top, geometry.bottom)
    lookup = owner._section_lookup(effective, geometry, owner.section_index_for_v,
                                   owner.normalize_page_sections)
    expected = sorted(
        entries,
        key=lambda entry: (
            lookup(geometry.source_to_canonical(int(entry.x), int(entry.y))[1]),
            owner.column_index_for_click(int(entry.x), geometry, int(entry.y)),
            geometry.source_to_canonical(int(entry.x), int(entry.y))[1],
        ),
    )
    assert len(calls) == 3 * count
    calls.clear()

    actual = owner.sort_entries_column_y(entries, geometry, sections)

    assert [id(entry) for entry in actual] == [id(entry) for entry in expected]
    assert len(calls) == 2 * count
