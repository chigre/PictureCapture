from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from picture_capture.design.page_design import (
    ColumnDesign,
    DictionaryPageLayout,
    IndentMode,
    LayoutLine,
    PageRegion,
    PageRegions,
)
from picture_capture.design.page_design_refined import refine_indent_semantics
from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.models import Entry
from picture_capture.training.baseline import (
    baseline_path_for_pdic,
    build_write_pdic_capture,
)
from picture_capture.training.export_v3 import (
    compare_automatic_and_final,
    select_page_range,
)
from picture_capture.training.legacy_scope_ui import resolve_export_indices


def _line(x: int, y: int, patch: np.ndarray) -> LayoutLine:
    return LayoutLine(
        column=0,
        y0=y,
        y1=y + 56,
        first_x=x,
        anchor_x=x,
        anchor_width=50,
        anchor_height=54,
        gap_before=20,
        patch=patch,
    )


def test_refinement_keeps_intermediate_indent_as_layout_not_entry():
    reference = 60.0
    body_lines = [
        _line(20, 80 + index * 80, np.zeros((12, 12), dtype=bool))
        for index in range(8)
    ]
    # A repeated quotation/continuation indent around 0.5h. Empty patches make
    # clear that position alone must not turn it into an entry family.
    middle_lines = [
        _line(50, 1200 + index * 80, np.zeros((12, 12), dtype=bool))
        for index in range(4)
    ]
    # True headword indent is a deeper family with a stable leading structure.
    entry_patch = np.zeros((12, 12), dtype=bool)
    entry_patch[:, :3] = True
    entry_lines = [
        _line(140, 1800 + index * 160, entry_patch.copy())
        for index in range(4)
    ]
    body = IndentMode(center=20.0, tolerance=8.0, lines=body_lines, role="body")
    middle = IndentMode(center=50.0, tolerance=8.0, lines=middle_lines)
    true_entry = IndentMode(center=140.0, tolerance=8.0, lines=entry_lines)
    column = ColumnDesign(
        index=0,
        left=40,
        right=800,
        gutter_after=40,
        lines=body_lines + middle_lines + entry_lines,
        indent_modes=[body, middle, true_entry],
        body_mode=body,
        # Simulate the permissive base classifier before refinement.
        entry_modes=[middle, true_entry],
    )
    region = PageRegion("body", (0, 0, 1000, 3000), (0, 0, 1000, 3000), "inferred")
    layout = DictionaryPageLayout(
        transform=LayoutTransform("identity"),
        source_size=(1000, 3000),
        canonical_size=(1000, 3000),
        regions=PageRegions(body=region),
        body_top=0,
        body_bottom=3000,
        columns=[column],
        ordinary_line_height=reference,
        ordinary_line_pitch=80.0,
        ordinary_char_width=56.0,
        ordinary_char_height=reference,
        indent_type="headword",
        reliable=True,
    )

    family = refine_indent_semantics(layout)

    assert family is not None
    assert family.offset_ratio > 1.5
    assert middle.role == "other_indent"
    assert true_entry.role == "entry"
    assert all(middle is not mode for mode in column.entry_modes)
    assert any(true_entry is mode for mode in column.entry_modes)


def test_training_diff_reports_added_deleted_moved_and_unchanged():
    automatic = [
        {"source_x": 50, "source_y": 100, "column": 0},
        {"source_x": 50, "source_y": 300, "column": 0},
        {"source_x": 1600, "source_y": 500, "column": 1},
    ]
    final = [
        {"source_x": 45, "source_y": 101, "column": 0},
        {"source_x": 45, "source_y": 325, "column": 0},
        {"source_x": 1608, "source_y": 900, "column": 1},
    ]

    diff = compare_automatic_and_final(automatic, final, line_height=60)

    assert diff["summary"] == {
        "automatic_count": 3,
        "final_count": 3,
        "unchanged_count": 1,
        "moved_count": 1,
        "added_count": 1,
        "deleted_count": 1,
    }
    assert diff["moved"][0]["source_y_delta"] == 25


def test_automatic_pdic_snapshot_survives_later_manual_save(tmp_path: Path):
    writes: list[list[Entry]] = []

    def original(_path: Path, entries: list[Entry], _width: int, _pages):
        writes.append(list(entries))

    writer = build_write_pdic_capture(original)
    pdic = tmp_path / "020093.pdic"
    automatic = [
        Entry(
            word="",
            x=57,
            y=133,
            confidence=0.96,
            ocr_source="ordinary_page_design",
            issue_type="ORDINARY_PAGE_DESIGN_ENTRY",
        )
    ]
    writer(pdic, automatic, 3200, ("020093.png", "@", "@"))
    snapshot = baseline_path_for_pdic(pdic)
    assert snapshot.exists()
    first = json.loads(snapshot.read_text(encoding="utf-8"))
    assert first["entries"][0]["source_y"] == 133

    # Even if a manual edit leaves many automatic Entry objects alive in memory,
    # a normal later save must not replace the already captured baseline.
    edited = automatic + [Entry(word="", x=45, y=160)]
    writer(pdic, edited, 3200, ("020093.png", "@", "@"))
    second = json.loads(snapshot.read_text(encoding="utf-8"))
    assert second == first
    assert len(writes) == 2


def test_training_page_range_is_inclusive_and_accepts_numeric_ids():
    pages = [Path(f"{number:06d}.png") for number in range(89, 100)]
    selected = select_page_range(pages, "92", "000096")
    assert [page.stem for page in selected] == [
        "000092", "000093", "000094", "000095", "000096"
    ]


def test_training_export_ui_range_accepts_named_numeric_and_reversed_ranges():
    pages = [Path(f"{number:06d}.png") for number in range(89, 100)]
    indices, error = resolve_export_indices(pages, "000092-96")
    assert error is None
    assert indices == [3, 4, 5, 6, 7]

    reversed_indices, error = resolve_export_indices(pages, "99-97")
    assert error is None
    assert reversed_indices == [8, 9, 10]

    one, error = resolve_export_indices(pages, "000093")
    assert error is None
    assert one == [4]


def test_training_diff_index_preserves_global_ties_and_tolerance():
    import random

    rng = random.Random(1127)
    for _ in range(120):
        def rows(count):
            return [
                {"source_x": rng.randrange(-20, 200),
                 "source_y": rng.randrange(-80, 81),
                 "column": rng.randrange(-1, 4),
                 "id": i}
                for i in range(count)
            ]

        automatic = rows(rng.randrange(0, 30))
        final = rows(rng.randrange(0, 30))
        height = rng.choice([0, 1, 8, 60, 1000])
        # String coordinates intentionally exercise the retained original
        # exhaustive path. Only those coordinates are converted back below.
        def legacy_rows(items):
            return [dict(row, column=str(row["column"]),
                         source_y=str(row["source_y"])) for row in items]

        indexed = compare_automatic_and_final(automatic, final, line_height=height)
        exhaustive = compare_automatic_and_final(
            legacy_rows(automatic), legacy_rows(final), line_height=height,
        )
        for key in ("added", "deleted"):
            for row in exhaustive[key]:
                row["column"] = int(row["column"])
                row["source_y"] = int(row["source_y"])
        for key in ("moved", "unchanged"):
            for pair in exhaustive[key]:
                for side in ("automatic", "final"):
                    row = pair[side]
                    row["column"] = int(row["column"])
                    row["source_y"] = int(row["source_y"])
        assert indexed == exhaustive


def test_training_diff_index_keeps_inclusive_bounds_and_original_index_ties():
    automatic = [
        {"source_x": 0, "source_y": 0, "column": 1},
        {"source_x": 1, "source_y": 0, "column": 1},
        {"source_x": 0, "source_y": 0, "column": 2},
    ]
    final = [
        {"source_x": 9, "source_y": 5, "column": 1},
        {"source_x": 8, "source_y": -5, "column": 1},
        {"source_x": 0, "source_y": 6, "column": 2},
    ]
    diff = compare_automatic_and_final(automatic, final, line_height=1)
    assert len(diff["moved"]) == 2
    assert diff["moved"][0]["automatic"] is automatic[0]
    assert diff["moved"][0]["final"] is final[0]
    assert diff["moved"][1]["automatic"] is automatic[1]
    assert diff["moved"][1]["final"] is final[1]
    assert diff["added"] == [final[2]]
    assert diff["deleted"] == [automatic[2]]

def test_ordinary_training_recompute_releases_pixels(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from PIL import Image
    import pytest
    from picture_capture.training import export_v3
    from picture_capture.models import AppSettings

    page = tmp_path / "page.png"
    with Image.new("RGB", (40, 60), "white") as source:
        source.save(page)
    owned = []
    normalize = export_v3.normalize_page_rgb

    def capture(opened):
        image = normalize(opened)
        owned.append(image)
        return image

    monkeypatch.setattr(export_v3, "normalize_page_rgb", capture)
    monkeypatch.setattr(export_v3, "read_page_sections", lambda _: [])
    def detect(image, settings, **kwargs):
        assert image.getpixel((0, 0)) == (255, 255, 255)
        assert settings.detection_method == "left_edge"
        return [], SimpleNamespace()
    monkeypatch.setattr(export_v3, "detect_entries", detect)
    try:
        assert export_v3._ordinary_recompute(page, AppSettings(), 0)[0] == []
        with pytest.raises(ValueError):
            owned[-1].getpixel((0, 0))

        def fail(*args, **kwargs):
            raise RuntimeError("synthetic detection failure")
        monkeypatch.setattr(export_v3, "detect_entries", fail)
        with pytest.raises(RuntimeError, match="synthetic detection failure"):
            export_v3._ordinary_recompute(page, AppSettings(), 0)
        with pytest.raises(ValueError):
            owned[-1].getpixel((0, 0))
    finally:
        for image in owned:
            image.close()
