"""Regression witnesses for shared OCR parameter contracts."""
from dataclasses import replace

import pytest

from picture_capture.models import AppSettings
from picture_capture.profile.ocr_parameter_contract import (
    OCR_BACKEND_FIELDS, retained_backend_overrides, validate_separator_safety_px,
)
from picture_capture.ui.settings.schema import SETTING_SPIN


@pytest.mark.parametrize("value", [0, 2, 50, 51, 1000, "1000"])
def test_separator_safety_range_matches_center(value):
    assert validate_separator_safety_px(value) == int(value)
    assert SETTING_SPIN["paddle_separator_safety_px"] == (0, 1000, 1)


@pytest.mark.parametrize("value", [-1, 1001, 2.5, "nan", "inf", "", "abc"])
def test_invalid_safety_value_is_not_silently_clamped(value):
    with pytest.raises(ValueError, match="0–1000"):
        validate_separator_safety_px(value)


def test_unrelated_profile_edit_preserves_existing_backend_values():
    original = AppSettings(profile_setup_version=1, ocr_language="jpn",
                           paddle_language="custom", tesseract_language="jpn+eng",
                           paddle_tesseract_psm=4, paddle_use_textline_orientation=True)
    changed = replace(original, dictionary_full_name="new title", paddle_language="ja")
    assert retained_backend_overrides(original, changed) == {
        key: getattr(original, key) for key in OCR_BACKEND_FIELDS
    }
    assert not retained_backend_overrides(original, replace(changed, ocr_language="eng"))
    assert not retained_backend_overrides(original, replace(changed, layout_writing_mode="vertical-rl"))
    assert not retained_backend_overrides(original, replace(changed, layout_text_direction="rtl"))
    assert not retained_backend_overrides(replace(original, profile_setup_version=0), changed)
