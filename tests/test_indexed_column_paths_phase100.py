"""Indexed curved column paths retain legacy reading order and identity."""
import random

import pytest

from picture_capture.geometry import reading_order as owner
from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.geometry.processing_models import ColumnPath, Geometry
from picture_capture.models import Entry
from picture_capture.persistence.page_sections import PageSection


def fixture(kind="identity", anchors=64, count=500):
    rng = random.Random(100)
    transform = LayoutTransform(kind)
    size = (1600, 4000) if kind in {"identity", "mirror_x"} else (4000, 1600)
    paths = [ColumnPath([(round(i * 4000 / (anchors - 1)),
                          col * 400 + rng.randrange(-25, 26))
                         for i in range(anchors)]) for col in range(3)]
    geometry = Geometry([0, 400, 800], [370, 440, 350], 0, 4000, paths, transform, size)
    canonical = [(rng.randrange(-40, 1250), rng.randrange(-50, 4050)) for _ in range(count)]
    canonical.extend((0, y) for y, _ in paths[0].points)
    canonical.extend([(400, 1000), (400, 1000), (410, 1000)])
    entries = [Entry(word=str(i), x=x, y=y) for i, (x, y) in enumerate(
        transform.canonical_to_source_point(u, v, size) for u, v in canonical)]
    sections = [PageSection(0, 1000), PageSection(1100, 2500), PageSection(2500, 4000)]
    return entries, geometry, sections


def identities(rows):
    return [id(row) for row in rows]


@pytest.mark.parametrize("kind", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
@pytest.mark.parametrize("anchors", [16, 64, 256])
def test_indexed_sorts_match_native_classification(kind, anchors, monkeypatch):
    entries, geometry, sections = fixture(kind, anchors)
    lookup = owner._indexed_column_lookup(entries, geometry)
    assert lookup is not None
    for entry in entries:
        u, v = geometry.source_to_canonical(entry.x, entry.y)
        assert lookup(u, v) == owner._column_index_canonical(u, v, geometry)
    expected = []
    with monkeypatch.context() as patch:
        patch.setattr(owner, "_indexed_column_lookup", lambda *_: None)
        for sort in (owner.sort_entries_reading_order, owner.sort_entries_column_y):
            expected.append(identities(sort(entries, geometry, sections)))
    for sort, result in zip((owner.sort_entries_reading_order, owner.sort_entries_column_y), expected):
        assert identities(sort(entries, geometry, sections)) == result


@pytest.mark.parametrize("fault", ["duplicate", "unordered", "fraction", "tuple_points", "patched_path", "patched_geometry", "short_paths"])
def test_unproven_paths_use_legacy_classifier(fault, monkeypatch):
    entries, geometry, _ = fixture(anchors=2 if fault == "short_paths" else 64)
    path = geometry.column_paths[0]
    if fault == "duplicate":
        path.points[2] = (path.points[1][0], path.points[2][1])
    elif fault == "unordered":
        path.points[2], path.points[3] = path.points[3], path.points[2]
    elif fault == "fraction":
        path.points[2] = (path.points[2][0], 0.5)
    elif fault == "tuple_points":
        path.points = tuple(path.points)
    elif fault == "patched_path":
        monkeypatch.setattr(ColumnPath, "x_at", lambda self, y: 3)
    elif fault == "patched_geometry":
        monkeypatch.setattr(Geometry, "x_at", lambda self, column, y: 40)
    assert owner._indexed_column_lookup(entries, geometry) is None


def test_no_persistent_index_after_geometry_edit():
    entries, geometry, sections = fixture()
    sort = owner.sort_entries_reading_order
    first = sort(entries, geometry, sections)
    geometry.column_paths[0].points[:] = [(y, x + 500) for y, x in geometry.column_paths[0].points]
    second = sort(entries, geometry, sections)
    reference = sorted(entries, key=lambda row: owner.entry_reading_order_key(row, geometry, sections))
    assert identities(second) == identities(reference)
    assert identities(first) != identities(second)


def test_injected_column_matcher_never_builds_native_index(monkeypatch):
    entries, geometry, sections = fixture()
    def forbidden(*args):
        pytest.fail("injected column classifier must not use native index")
    monkeypatch.setattr(owner, "_indexed_column_lookup", forbidden)
    def column(x, geometry, y):
        return 0
    result = owner.sort_entries_column_y(entries, geometry, sections, column_fn=column)
    assert len(result) == len(entries)
