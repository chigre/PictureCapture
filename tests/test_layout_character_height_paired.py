"""Independent physical row evidence for noisy marker-profile pages."""
from dataclasses import replace

import numpy as np
from PIL import Image
import pytest

from picture_capture.layout.character_height import (
    apply_character_height_fallback, observed_character_height,
)
from picture_capture.layout.detection import LayoutEstimate
from picture_capture.models import AppSettings


class _Backend:
    @staticmethod
    def analysis_ink_mask(gray, settings):
        return gray < 128


def _page(*, starts=(10, 300), pitch=22, offset=0, missing=False, different=False):
    page = np.full((940, 600), 255, dtype=np.uint8)
    for index, left in enumerate(starts):
        for i in range(24):
            top = 10 + i * pitch + index * 7
            h = (13, 16, 16, 17, 18)[i % 5]
            page[top:top + h, left:left + 90:3] = 0
            if index and missing:
                continue
            other = h if different else 17
            page[top + offset:top + offset + other, left + 150:left + 240:3] = 0
    estimate = LayoutEstimate(
        columns=len(starts), start_y=0, bottom_y=len(page), column_width=260,
        manual_x=10, character_height=11, row_padding=1, gutter=30, source_boxes=0,
        column_starts=starts, method="projection_fallback",
    )
    settings = AppSettings(profile_symbol_inventory_version=1, profile_allow_marker_prefix=True,
                           profile_entry_marker_symbols="○●")
    return Image.fromarray(page), settings, estimate


def test_paired_bands_confirm_text_height_without_changing_geometry():
    image, settings, estimate = _page()
    observed, stats = observed_character_height(image, settings, estimate, _Backend)
    assert observed == 16
    assert stats["paired_columns"] == 2
    assert stats["samples"] == 38
    assert stats["spread"] <= 4
    updated = apply_character_height_fallback(image, settings, estimate, _Backend)
    assert updated == replace(estimate, character_height=16,
                              method="projection_fallback+observed_character_height=16(n=38)")
    assert estimate.character_height == 11
    measured = replace(estimate, method="reliable_fusion+paddle")
    assert apply_character_height_fallback(image, settings, measured, _Backend) is measured


@pytest.mark.parametrize("options", [
    {"starts": (10,)}, {"missing": True}, {"pitch": 36}, {"offset": 5},
    {"different": True}, {"starts": (10, 10)},
])
def test_insufficient_or_contradictory_bands_leave_height_unverified(options):
    image, settings, estimate = _page(**options)
    value, stats = observed_character_height(image, settings, estimate, _Backend)
    assert value is None
    assert "paired_columns" not in stats


@pytest.mark.parametrize("option,value", [
    ("layout_transform", "mirror_x"), ("profile_symbol_inventory_version", 0),
    ("profile_entry_marker_symbols", "  "), ("profile_allow_marker_prefix", False),
    ("profile_symbol_inventory_enabled", False),
])
def test_marker_profile_is_required_for_paired_retry(option, value):
    image, settings, estimate = _page()
    setattr(settings, option, value)
    assert observed_character_height(image, settings, estimate, _Backend)[0] is None
