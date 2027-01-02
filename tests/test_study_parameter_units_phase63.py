"""Study input units follow saved settings, not GUI display conversions."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from study_parameter_schema import (
    INTEGER_FIELDS, STUDY_RANGES, UI_PERCENT_TO_SOURCE_PX,
    SOURCE_PIXEL_FIELDS, describe_study_parameters,
)
from evaluate_page_detection_study import validate_overrides, apply_study_overrides
from picture_capture.models import AppSettings
from picture_capture.geometry.layout_percent_helpers import LAYOUT_PERCENT_AXES


def test_all_study_field_types_match_current_app_settings_defaults():
    settings = AppSettings()
    description = describe_study_parameters()
    assert set(description) == set(STUDY_RANGES)
    for name, row in description.items():
        expected = {"boolean": bool, "string": str, "integer": int,
                    "number": float}[row["type"]]
        assert type(getattr(settings, name)) is expected, name
    assert INTEGER_FIELDS <= STUDY_RANGES.keys()


def test_ui_percent_conversion_contract_matches_production():
    expected = {name: "image_" + axis for name, axis in LAYOUT_PERCENT_AXES.items()
                if name in STUDY_RANGES}
    expected["paddle_left_tolerance"] = "configured_column_width"
    assert UI_PERCENT_TO_SOURCE_PX == expected
    assert set(expected) <= SOURCE_PIXEL_FIELDS <= STUDY_RANGES.keys()
    for key, denominator in expected.items():
        row = describe_study_parameters()[key]
        assert row["type"] == "integer"
        assert row["unit"] == "source_px"
        assert row["ui_percent_denominator"] == denominator


@pytest.mark.parametrize("key,value", [
    ("character_height", 26), ("column_width", 700),
    ("paddle_left_tolerance", 34), ("paddle_header_search_height", 100),
])
def test_study_override_is_direct_pixels_not_ui_percentage(key, value):
    settings = AppSettings()
    apply_study_overrides(settings, {key: value})
    assert type(getattr(settings, key)) is int
    assert getattr(settings, key) == value
    with pytest.raises(ValueError):
        validate_overrides({key: 1.25})


def test_native_percent_and_fraction_are_not_confused():
    description = describe_study_parameters()
    assert description["paddle_band_width_ratio"]["unit"] == "percent"
    assert description["paddle_separator_roi_width_ratio"]["unit"] == "percent"
    assert description["separator_y_ink_safe_existing_ink_ratio"]["unit"] == "fraction_0_to_1"
    assert description["separator_y_max_shift_ratio"]["unit"] == "line_height_multiple"
    assert validate_overrides({"paddle_band_width_ratio": 42.5,
                               "separator_y_ink_safe_existing_ink_ratio": .045}) == {
        "paddle_band_width_ratio": 42.5,
        "separator_y_ink_safe_existing_ink_ratio": .045}
