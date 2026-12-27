"""Regression witnesses for shared OCR parameter contracts."""
from dataclasses import replace

import pytest

from picture_capture.models import AppSettings
from picture_capture.profile.ocr_parameter_contract import (
    OCR_BACKEND_FIELDS, retained_backend_overrides, validate_separator_safety_px,
    validate_lens_timeout, profile_validation_changed,
)
from picture_capture.ui.settings.schema import SETTING_SPIN


@pytest.mark.parametrize("value", [0, 2, 49, 50, "50"])
def test_separator_safety_range_matches_center(value):
    assert validate_separator_safety_px(value) == int(value)
    assert SETTING_SPIN["paddle_separator_safety_px"] == (0, 50, 1)


@pytest.mark.parametrize("value", [-1, 51, 1000, 2.5, "nan", "inf", "", "abc"])
def test_invalid_safety_value_is_not_silently_clamped(value):
    with pytest.raises(ValueError, match="0–50"):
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


@pytest.mark.parametrize("field,value", [
    ("paddle_separator_safety_px", 3), ("paddle_left_tolerance", 0),
    ("profile_header_percent", 12.5), ("column_width", 1777),
    ("ocr_language", "jpn"), ("dictionary_body_page_range", "5-100"),
])
def test_processing_edits_invalidate_representative_pages(field, value):
    old = AppSettings(profile_last_validated_pages=["sample.png"])
    new = replace(old, **{field: value})
    assert profile_validation_changed(old, new)
    assert old.profile_last_validated_pages == ["sample.png"]
    assert not profile_validation_changed(old, replace(old, guide_opacity=17))
    assert not profile_validation_changed(old, replace(old, dictionary_full_name="edited"))
    assert not profile_validation_changed(replace(old, profile_last_validated_pages=[]), new)


@pytest.mark.parametrize("field,good,bad", [
    ("paddle_separator_search_ratio", [0.05, 0.3, 0.8], [0, 0.049, 0.81, 2]),
    ("separator_y_max_shift_ratio", [0, 0.45, 1.5], [-0.01, 1.51]),
    ("paddle_separator_roi_width_ratio", [10, 60, 100], [0, 9.9, 101]),
])
def test_refinement_input_matches_effective_engine_bounds(field, good, bad):
    from picture_capture.profile.ocr_parameter_contract import validate_refinement_input
    for value in good:
        assert validate_refinement_input(field, value) == value
    for value in (*bad, "nan", "inf", ""):
        with pytest.raises(ValueError):
            validate_refinement_input(field, value)
    assert SETTING_SPIN[field][:2] == (good[0], good[-1])


def test_y_help_has_single_owner_and_explains_effective_zero():
    from picture_capture.ui.settings import schema, refinement_settings_help
    help_text = schema.SETTING_HELP["paddle_separator_safety_px"]
    assert help_text == refinement_settings_help.REFINEMENT_SETTING_HELP["paddle_separator_safety_px"]
    assert all(term in help_text for term in ("0–50", "默认2", "至少保留1px", "字顶", "允许0px"))


@pytest.mark.parametrize("field", [
    "paddle_height_ratio", "paddle_boldness_ratio", "paddle_min_candidate_score",
    "paddle_rec_score_threshold", "paddle_alignment_min_similarity",
    "paddle_header_rule_ink_ratio", "paddle_max_input_side",
    "paddle_lens_default_confidence", "paddle_separator_band_radius", "paddle_separator_column_margin",
    "darkness_threshold", "dark_area_percent", "row_step_multiplier",
    "white_threshold_high", "white_threshold_low",
])
def test_reviewed_numeric_contracts_match_settings_center_controls(field):
    from picture_capture.profile.ocr_parameter_contract import REVIEWED_INPUT_BOUNDS, validate_reviewed_input
    lower, upper, integer = REVIEWED_INPUT_BOUNDS[field]
    assert SETTING_SPIN[field][:2] == (lower, upper)
    for value in (lower, upper):
        assert validate_reviewed_input(field, value) == value
    for value in (lower - 0.01, upper + 0.01, "nan", "inf", ""):
        with pytest.raises(ValueError):
            validate_reviewed_input(field, value)
    if integer:
        with pytest.raises(ValueError):
            validate_reviewed_input(field, lower + 0.5)


def test_white_threshold_order_is_explicit():
    from picture_capture.profile.ocr_parameter_contract import validate_white_threshold_order
    validate_white_threshold_order(AppSettings(white_threshold_high=900, white_threshold_low=700))
    with pytest.raises(ValueError, match="白度下限"):
        validate_white_threshold_order(AppSettings(white_threshold_high=600, white_threshold_low=700))


def test_configured_profile_only_reseeds_on_deliberate_structure_or_language_change():
    from dataclasses import replace
    from picture_capture.models import AppSettings
    from picture_capture.profile.ocr_parameter_contract import should_reseed_headword_preset
    old = AppSettings(profile_setup_version=1, dictionary_profile_id="latin_regular",
                      ocr_language="eng", paddle_gap_ratio=1.23,
                      paddle_pos_search_chars=88, paddle_require_visual_cue=False)
    for new in (
        replace(old, dictionary_full_name="renamed"),
        replace(old, profile_header_percent=12),
        replace(old, profile_headword_tuning_level=1),
    ):
        assert not should_reseed_headword_preset(old, new, "latin_regular")
        assert new.paddle_gap_ratio == 1.23
    assert should_reseed_headword_preset(old, old, "latin_regular", explicit=True)
    assert should_reseed_headword_preset(old, old, "marker_prefixed")
    assert should_reseed_headword_preset(old, replace(old, ocr_language="jpn"), "latin_regular")
    assert should_reseed_headword_preset(replace(old, profile_setup_version=0), old, "latin_regular")


@pytest.mark.parametrize("field,value", [
    ("paddle_require_visual_cue", False), ("paddle_pos_search_chars", 41),
    ("paddle_refine_separator_y", False), ("separator_y_ink_safe_max_fraction", 0.12),
    ("analysis_denoise_strength", "strong"), ("column_track_radius", 7.5),
])
def test_newly_reviewed_recognition_fields_invalidate_old_sample_evidence(field, value):
    from dataclasses import replace
    from picture_capture.models import AppSettings
    from picture_capture.profile.ocr_parameter_contract import profile_validation_changed
    old = AppSettings(profile_last_validated_pages=["sample.png"])
    old_value = getattr(old, field)
    if old_value == value:
        old = replace(old, **{field: not value if isinstance(value, bool) else
                              value + 1 if isinstance(value, (int, float)) else "auto"})
    assert profile_validation_changed(old, replace(old, **{field: value}))


def test_headword_dependency_notes_preserve_distinct_roles_and_explain_empty_tail():
    from picture_capture.profile.ocr_parameter_contract import headword_dependency_notes
    valid = dict(ordinary=True, numbered=False, marker=False, bracket=True, single=True,
                 marker_inventory=False, tail_required=True, tail_selected=True,
                 tail_rescue=False, lane_required=True, right_context=True)
    assert headword_dependency_notes(**valid) == []
    notes = headword_dependency_notes(**dict(valid, marker=True, tail_selected=False,
                                            lane_required=False, single=False))
    assert any("括号词头不受" in note for note in notes)
    assert any("未选任何词后结构" in note for note in notes)
    assert any("lane容差" in note for note in notes)
    assert any("右侧检测宽度" in note for note in notes)
    assert any("视觉补救" in note for note in
               headword_dependency_notes(**dict(valid, tail_selected=False, tail_rescue=True)))
    assert not any("未选任何词后结构" in note for note in
                   headword_dependency_notes(**dict(valid, tail_selected=False, tail_required=False)))


@pytest.mark.parametrize("name,value", [
    ("profile_tail_allow_pos", False), ("profile_allow_marker_prefix", True),
    ("profile_symbol_inventory_enabled", False), ("profile_symbol_template_mode", "off"),
    ("profile_cjk_right_context_width_percent", 95), ("paddle_lens_timeout", 90),
    ("paddle_ocr_version", "PP-OCRv5"),
])
def test_profile_recognition_configuration_changes_invalidate_sample_evidence(name, value):
    old = AppSettings(profile_last_validated_pages=["sample.png"])
    assert getattr(old, name) != value
    assert profile_validation_changed(old, replace(old, **{name: value}))


@pytest.mark.parametrize("value", [10, 11, 60, 3600, "10"])
def test_lens_timeout_matches_effective_runtime_minimum(value):
    assert validate_lens_timeout(value) == int(value)


@pytest.mark.parametrize("value", [0, 1, 9, 9.5, 10.5, "nan", "inf", "", "abc"])
def test_lens_timeout_rejects_values_that_runtime_would_silently_raise(value):
    with pytest.raises(ValueError, match="至少10秒"):
        validate_lens_timeout(value)


def test_lens_timeout_help_and_save_validation_describe_same_floor():
    from pathlib import Path
    from picture_capture.ui.settings.help_catalog import SETTING_HELP
    from picture_capture.ui.settings import field_form_runtime
    assert "最低等待设置为10秒" in SETTING_HELP["paddle_lens_timeout"]
    assert "低于10秒会被提升为10秒" in SETTING_HELP["paddle_lens_timeout"]
    source = Path(field_form_runtime.__file__).read_text(encoding="utf-8")
    assert "validate_lens_timeout(" in source


@pytest.mark.parametrize("field,lower,upper", [
    ("page_section_width", 1, 20),
    ("crop_preview_font_size", 5, 200),
])
def test_quick_only_numeric_bounds_match_existing_compact_controls(field, lower, upper):
    from picture_capture.profile.ocr_parameter_contract import (
        QUICK_ONLY_INPUT_BOUNDS, validate_reviewed_input,
    )
    assert QUICK_ONLY_INPUT_BOUNDS[field] == (lower, upper, True)
    assert validate_reviewed_input(field, lower) == lower
    assert validate_reviewed_input(field, upper) == upper
    for value in (lower - 1, upper + 1, lower + 0.5, "nan", "inf", ""):
        with pytest.raises(ValueError):
            validate_reviewed_input(field, value)


@pytest.mark.parametrize(("field", "bad_value"), [
    ("page_section_width", "21"),
    ("crop_preview_font_size", "201"),
])
def test_quick_apply_enforces_quick_only_bounds_before_live_mutation(
    monkeypatch, field, bad_value,
):
    from types import SimpleNamespace
    import re
    from picture_capture.ui import quick_settings_apply as quick

    class Value:
        def __init__(self, value):
            self.value = value

        def get(self):
            return self.value

    settings = AppSettings()
    original = getattr(settings, field)
    app = SimpleNamespace(
        _batch_active=False,
        settings=settings,
        quick_vars={field: Value(bad_value)},
        quick_field_casts={field: int},
        _quick_trace_ready=False,
        quick_pixel_vars={},
        _quick_geometry_edit_source={},
        quick_bool_vars={},
        quick_color_vars={},
        lens_mode_var=Value("off"),
        hide_var=Value(False),
        polygon_var=Value(False),
        image=None,
        autosave_var=Value(False),
        status_var=SimpleNamespace(set=lambda *_args: None),
        show_error=lambda *_args: None,
        sync_quick_settings=lambda: None,
        redraw=lambda: None,
    )
    monkeypatch.setattr(
        quick, "stage_main_only_editor_draft_for_view", lambda _app: True,
    )
    deps = {
        "LAYOUT_PERCENT_AXES": set(),
        "_layout_percent_to_pixels": lambda *_args: 0,
        "normalize_content_font_setting": lambda value: value,
        "language_effective_settings": lambda *_args: {},
        "LENS_MODE_VALUES": {"off": "off"},
        "re": re,
    }

    assert quick.apply_quick_settings(
        app, show_status=False, persist=False, silent_errors=True, deps=deps,
    ) is False
    assert getattr(settings, field) == original
