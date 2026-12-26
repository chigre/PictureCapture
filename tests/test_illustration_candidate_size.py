"""Candidate width and height thresholds, including pixel and percentage units."""
from picture_capture.models import AppSettings
from picture_capture.illustration.candidate_size import illustration_candidate_min_dimensions


def test_percent_dimensions_follow_analysis_crop_axes():
    settings = AppSettings()
    assert illustration_candidate_min_dimensions(settings, 2000, 3000) == (110, 84)
    settings.illustration_detect_min_width = 5
    settings.illustration_detect_min_height = 3
    assert illustration_candidate_min_dimensions(settings, 2000, 3000) == (100, 90)


def test_pixel_dimensions_are_not_rescaled():
    settings = AppSettings()
    settings.illustration_detect_size_unit = "px"
    settings.illustration_detect_min_width = 120
    settings.illustration_detect_min_height = 85
    assert illustration_candidate_min_dimensions(settings, 2000, 3000) == (120, 85)
    assert illustration_candidate_min_dimensions(settings, 500, 800) == (120, 85)


def test_invalid_unit_falls_back_to_percent_and_negative_dimensions_clamp():
    settings = AppSettings()
    settings.illustration_detect_size_unit = "invalid"
    settings.illustration_detect_min_width = -10
    settings.illustration_detect_min_height = 3
    assert illustration_candidate_min_dimensions(settings, 2000, 3000) == (0, 90)


def test_new_illustration_size_inputs_are_validated_in_effective_unit():
    import pytest
    from picture_capture.illustration.candidate_size import validate_illustration_edits
    settings = AppSettings(illustration_detect_size_unit="px", illustration_detect_min_width=120)
    validate_illustration_edits(settings, {"illustration_detect_min_width"})
    settings.illustration_detect_size_unit = "%"
    with pytest.raises(ValueError, match="illustration_detect_min_width"):
        validate_illustration_edits(settings, {"illustration_detect_size_unit"})
    validate_illustration_edits(settings, {"guide_color"})
    settings.illustration_detect_min_width = 100
    validate_illustration_edits(settings, {"illustration_detect_size_unit"})
    settings.illustration_detect_min_height = float("nan")
    with pytest.raises(ValueError):
        validate_illustration_edits(settings, {"illustration_detect_min_width"})


def test_new_illustration_scalar_limits_match_existing_controls():
    import pytest
    from picture_capture.illustration.candidate_size import ILLUSTRATION_INPUT_BOUNDS, validate_illustration_edits
    from picture_capture.ui.settings.schema import SETTING_SPIN
    for name, (low, high, integer) in ILLUSTRATION_INPUT_BOUNDS.items():
        assert SETTING_SPIN[name][:2] == (low, high)
        settings = AppSettings()
        for value in (low, high):
            setattr(settings, name, value)
            validate_illustration_edits(settings, {name})
        for value in (low - 1, high + 1, float("nan"), float("inf")):
            setattr(settings, name, value)
            with pytest.raises(ValueError):
                validate_illustration_edits(settings, {name})
        if integer:
            setattr(settings, name, low + 0.5)
            with pytest.raises(ValueError):
                validate_illustration_edits(settings, {name})
