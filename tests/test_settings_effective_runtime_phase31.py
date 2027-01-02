"""Phase 31: source geometry and branch-specific parameter witnesses."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from picture_capture.models import AppSettings
from picture_capture.geometry.column_offsets import column_start_offsets_canonical, apply_column_start_offsets
from picture_capture.geometry.column_tracking_math import _column_tracking_dimensions
from picture_capture.ordinary.ink_threshold import ink_mask
from picture_capture.ordinary.compound_heads import compound_head_mode_enabled


def test_column_offsets_are_independent_pixels():
    settings = AppSettings(column_start_offsets=[5, -7])
    offsets = column_start_offsets_canonical(settings, 3, 1000, source_px_fn=lambda v: round(v))
    assert offsets == [5, -7, 0]
    assert apply_column_start_offsets([30, 300, 600], offsets, gutter=20, max_x=999) == [35, 293, 600]


@pytest.mark.parametrize("field,value,expected", [
    ("column_track_radius", 10, (60, 60, 5)),
    ("column_track_block_height", 10, (30, 200, 16)),
    ("column_track_max_step", 20, (30, 60, 12)),
])
def test_tracking_relative_dimensions(field, value, expected):
    settings = AppSettings(column_track_radius=5, column_track_block_height=3, column_track_max_step=8)
    assert _column_tracking_dimensions(600, 2000, settings) == (30, 60, 5)
    assert _column_tracking_dimensions(600, 2000, replace(settings, **{field: value})) == expected


def test_fixed_threshold_uses_rgb_sum_units():
    gray = np.asarray([[0, 99, 100, 149, 150, 255]], dtype=np.uint8)
    settings = AppSettings(analysis_threshold_mode="fixed", darkness_threshold=300)
    assert ink_mask(gray, settings).tolist() == [[True, True, False, False, False, False]]
    assert ink_mask(gray, replace(settings, darkness_threshold=450)).tolist() == [[True, True, True, True, False, False]]


def test_compound_head_compatibility_gate():
    layout = SimpleNamespace(indent_type="none", transform=SimpleNamespace(kind="identity"))
    settings = AppSettings(ordinary_compound_head_enabled=True,
                           profile_cjk_allow_single_headword=True,
                           layout_writing_mode="horizontal-tb", layout_text_direction="ltr")
    assert compound_head_mode_enabled(layout, settings, cjk=True)
    assert not compound_head_mode_enabled(layout, settings, cjk=False)
    for field, value in (
        ("ordinary_compound_head_enabled", False),
        ("profile_cjk_allow_single_headword", False),
        ("layout_writing_mode", "vertical-rl"),
        ("layout_text_direction", "rtl"),
    ):
        assert not compound_head_mode_enabled(layout, replace(settings, **{field: value}), cjk=True)
    layout.indent_type = "body"
    assert not compound_head_mode_enabled(layout, settings, cjk=True)
