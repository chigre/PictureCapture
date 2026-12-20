"""Compound display-head strategy: pixels, role fusion, opt-in and persistence."""
from types import SimpleNamespace as NS

import numpy as np
import pytest
from PIL import Image

from picture_capture.models import AppSettings
from picture_capture.ordinary.compound_heads import (
    apply_compound_head_roles, compound_head_mode_enabled, find_compound_heads,
    match_compound_rows,
)
from picture_capture.proofreading.classification import get_layout_line_classification


def sample(scale=1):
    # Sparse large glyph (two ink groups separated by a small internal gap),
    # two metadata rows, regular body, and a large centered category title.
    ink = np.zeros((350, 620), dtype=bool)
    ink[20:43, 27:65] = True
    ink[50:75, 32:68] = True
    ink[18:29, 98:146] = True
    ink[48:65, 98:260] = True
    ink[95:130, 27:65] = True
    ink[95:130, 98:260] = True
    ink[155:214, 220:310] = True
    # Near-edge large mark with only one side text row is not a head.
    ink[250:305, 27:68] = True
    ink[262:290, 98:260] = True
    return ink.repeat(scale, axis=0).repeat(scale, axis=1)


@pytest.mark.parametrize("scale", [1, 2, 3])
def test_compound_pixels_require_two_rows_and_merge_sparse_strokes(scale):
    boxes = find_compound_heads(sample(scale), 25*scale, 600*scale, 40*scale)
    assert boxes == [(27*scale, 20*scale, 68*scale, 75*scale)]
    assert find_compound_heads(sample(scale), 25*scale, 600*scale, 40*scale,
                               minimum_height_ratio=1.50) == []


def test_empty_and_too_narrow_columns_are_safe():
    assert not find_compound_heads(np.zeros((350, 600), dtype=bool), 25, 600, 40)
    assert not find_compound_heads(sample(), 25, 80, 40)
    assert not find_compound_heads(sample(), 25, 600, float("nan"))


def test_match_existing_rows_once_only():
    a, b = NS(y0=20), NS(y0=150)
    boxes = [(27, 20, 68, 75), (28, 23, 68, 78), (27, 90, 68, 144)]
    assert match_compound_rows(NS(lines=[a, b]), boxes, 40) == [(a, boxes[0])]
    assert match_compound_rows(NS(lines=[]), boxes, 40) == []


def test_role_materialization_keeps_body_and_classifies_large_head():
    settings = AppSettings(ordinary_compound_head_enabled=True)
    rows = [NS(y0=y, y1=y+25, role="body") for y in (20, 50, 95, 155, 250)]
    layout = NS(ordinary_line_height=40, body_top=10, body_bottom=360,
                columns=[NS(left=25, right=600, lines=rows)])
    with Image.new("L", (620, 370), 255) as image:
        with Image.fromarray(np.where(sample(), 0, 255).astype(np.uint8)) as pixels:
            image.paste(pixels, (0, 10))
        before = image.tobytes()
        diagnostics = []
        assert apply_compound_head_roles(image, layout, settings, diagnostics=diagnostics) == 1
        assert image.tobytes() == before
    assert [row.role for row in rows] == ["entry", "body", "body", "body", "body"]
    meta = get_layout_line_classification(rows[0])
    assert meta.entry_source == "large_head" and meta.entry_scale == "oversized"
    assert meta.detected_head_height == 55
    assert diagnostics[0]["source_box"] == (27, 30, 68, 85)
    assert diagnostics[0]["detector_output"] is True


def test_opt_in_guard_and_settings_round_trip(tmp_path):
    layout = NS(indent_type="none", transform=NS(kind="identity"))
    settings = AppSettings()
    assert not compound_head_mode_enabled(layout, settings, cjk=True)
    settings.ordinary_compound_head_enabled = True
    settings.ordinary_compound_head_min_height_ratio = 1.2
    settings.ordinary_compound_head_lane_width_ratio = 1.7
    assert compound_head_mode_enabled(layout, settings, cjk=True)
    assert not compound_head_mode_enabled(layout, settings, cjk=False)
    layout.transform.kind = "mirror_x"
    assert not compound_head_mode_enabled(layout, settings, cjk=True)
    layout.transform.kind = "identity"
    layout.indent_type = "body"
    assert not compound_head_mode_enabled(layout, settings, cjk=True)
    path = tmp_path / "settings.json"
    settings.to_json(path)
    loaded = AppSettings.from_json(path)
    assert loaded.ordinary_compound_head_enabled is True
    assert loaded.ordinary_compound_head_min_height_ratio == 1.2
    assert loaded.ordinary_compound_head_lane_width_ratio == 1.7
    with pytest.raises(ValueError):
        loaded.ordinary_compound_head_min_height_ratio = float("nan")
    with pytest.raises(ValueError):
        loaded.ordinary_compound_head_lane_width_ratio = 2.5


def test_profile_components_round_trip(tmp_path):
    from picture_capture.profile.dictionary import write_project_profile, apply_project_profile_components

    path = tmp_path / "dictionary_profile.json"
    settings = AppSettings(dictionary_profile_id="cjk_visual", ordinary_compound_head_enabled=True,
                           ordinary_compound_head_min_height_ratio=1.25,
                           ordinary_compound_head_lane_width_ratio=1.7)
    from picture_capture.profile.indent_ui import apply_indent_type_label, indent_type_label

    apply_indent_type_label(settings, "无明显缩进")
    write_project_profile(path, settings, force=True)
    restored = AppSettings()
    apply_project_profile_components(path, restored)
    assert restored.ordinary_compound_head_enabled is True
    assert restored.ordinary_compound_head_min_height_ratio == 1.25
    assert restored.ordinary_compound_head_lane_width_ratio == 1.7
    assert indent_type_label(restored) == "无明显缩进"


def test_layout_core_routes_opt_in_exclusively_to_compound_evidence(monkeypatch):
    from picture_capture.layout import core_understanding as core

    def unexpected(*args, **kwargs):
        pytest.fail("legacy detector or deduplicator ran in compound-head mode")

    for name in ("detect_ordinary_large_head_entries", "detect_ordinary_symbol_entries",
                 "_suppress_display_head_duplicate_entries", "_suppress_large_evidence_duplicate_entries"):
        monkeypatch.setattr(core, name, unexpected)
    settings = AppSettings(ordinary_compound_head_enabled=True)
    rows = [NS(y0=y, y1=y+25, role="body") for y in (20, 50, 95, 155, 250)]
    layout = NS(ordinary_line_height=40, body_top=10, body_bottom=360,
                source_size=(620, 370),
                transform=NS(kind="identity", canonical_to_source_point=lambda x, y, _: (x, y)),
                indent_type="none", columns=[NS(left=25, right=600, lines=rows)])
    with Image.new("L", layout.source_size, 255) as image:
        with Image.fromarray(np.where(sample(), 0, 255).astype(np.uint8)) as pixels:
            image.paste(pixels, (0, 10))
        diagnostics = []
        assert core._apply_universal_ordinary_evidence(
            image, NS(layout=layout), settings, compound_mode=True,
            large_head_diagnostics=diagnostics,
        ) == (0, 1)
    assert [row.role for row in rows] == ["entry", "body", "body", "body", "body"]
    assert diagnostics[0]["evidence"] == "compound_attributes"
