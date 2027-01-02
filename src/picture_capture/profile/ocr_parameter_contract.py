"""UI parameter contracts shared by the OCR settings entrypoints."""

OCR_BACKEND_FIELDS = (
    "paddle_language", "tesseract_language",
    "paddle_tesseract_psm", "paddle_use_textline_orientation",
)


def validate_lens_timeout(value):
    """Reject values that the Lens adapter would silently raise to 10 seconds."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Google Lens 超时必须为至少10秒的整数。") from exc
    if number < 10 or not number.is_integer():
        raise ValueError("Google Lens 超时必须为至少10秒的整数；低于10秒会被运行时提升为10秒。")
    return int(number)


def validate_separator_safety_px(value):
    """Use the original quick-edit 0–50 px range, without clamping."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Y精修安全留白必须为0–50的整数（原图px）。") from exc
    if not 0 <= number <= 50 or not number.is_integer():
        raise ValueError("Y精修安全留白必须为0–50的整数（原图px）。")
    return int(number)


def profile_inputs_configured(settings):
    """An explicit parser draft is configured even before setup confirmation.

    Reused project parameters and saved partial drafts may deliberately lack
    the completion marker. Their explicit parser controls still distinguish
    them from a fresh default or an unmigrated legacy Profile.
    """
    return bool(getattr(settings, "profile_setup_version", 0)
                or getattr(settings, "profile_parser_controls_version", 0))


def retained_backend_overrides(previous, current):
    """Retain configured backends on an unrelated edit of an existing Profile.

    A new Profile or changed language/orientation uses the usual mapping.
    Lens is deliberately excluded because it follows the headword language.
    """
    if (not profile_inputs_configured(previous)
            or previous.ocr_language != current.ocr_language
            or previous.layout_writing_mode != current.layout_writing_mode
            or previous.layout_text_direction != current.layout_text_direction):
        return {}
    return {name: getattr(previous, name) for name in OCR_BACKEND_FIELDS
            if hasattr(previous, name)}


# Explicitly reviewed processing inputs; display settings and export metadata
# are deliberately excluded. This is not an exhaustive Profile fingerprint.
VALIDATION_SENSITIVE_FIELDS = (
    # Lens language is derived from ocr_language, not an independent input.
    "ocr_language", *OCR_BACKEND_FIELDS,
    "paddle_use_paddleocr", "paddle_compare_tesseract", "paddle_enable_lens",
    "paddle_lens_mode", "paddle_preprocessing", "paddle_max_input_side",
    "paddle_band_width_ratio", "paddle_band_left_margin", "paddle_left_tolerance",
    "paddle_height_ratio", "paddle_boldness_ratio", "paddle_min_candidate_score",
    "paddle_rec_score_threshold", "paddle_line_merge_y_ratio", "paddle_gap_ratio",
    "paddle_alignment_y_tolerance_ratio", "paddle_alignment_min_similarity",
    "paddle_conflict_review_margin", "darkness_threshold", "dark_area_percent",
    "white_threshold_high", "white_threshold_low", "row_step_multiplier",
    "ordinary_right_divisor", "upward_ratio", "whitespace_adjustment",
    "physical_row_projection_width_percent",
    "analysis_threshold_mode", "analysis_denoise_enabled", "analysis_denoise_strength",
    "layout_denoise_enabled", "analysis_left", "analysis_right",
    "layout_mask_illustrations", "layout_mask_illustrations_use_existing",
    "illustration_detect_gray_threshold", "illustration_detect_size_unit",
    "illustration_detect_min_width", "illustration_detect_min_height",
    "illustration_detect_min_occupancy_percent", "illustration_detect_padding",
    "illustration_detect_right_padding",
    "follow_column_deformation", "column_track_radius", "column_track_block_height",
    "column_track_max_step", "ordinary_compound_head_auto_enabled",
    "ordinary_compound_head_enabled", "ordinary_compound_head_min_height_ratio",
    "ordinary_compound_head_lane_width_ratio",
    "paddle_require_visual_cue", "paddle_require_pos_or_symbol",
    "paddle_remove_syllable_separators", "paddle_pos_search_chars",
    "paddle_auto_header_rule", "paddle_header_search_height",
    "paddle_header_rule_ink_ratio", "paddle_header_rule_margin",
    "paddle_tesseract_rescue", "paddle_tesseract_auto_psm",
    "paddle_dual_ocr_arbitration", "paddle_refine_separator_y",
    "separator_y_ink_safe_max_fraction", "separator_y_ink_safe_ink_threshold",
    "separator_y_ink_safe_existing_ink_ratio", "separator_y_ink_safe_gap_ink_ratio",
    "paddle_headword_regex", "paddle_pos_regex", "paddle_special_symbol_regex",
    "paddle_separator_safety_px", "paddle_separator_band_radius",
    "paddle_separator_search_ratio", "paddle_separator_roi_width_ratio",
    "paddle_separator_column_margin", "separator_y_max_shift_ratio",
    "layout_writing_mode", "layout_text_direction", "layout_transform",
    "layout_columns_policy", "layout_column_separator_mode",
    "columns", "start_y", "bottom_y", "manual_x", "column_width", "gutter",
    "column_start_offsets",
    "character_height", "row_padding", "body_indent", "horizontal_tolerance",
    "dictionary_body_page_range", "dictionary_profile_id",
    "profile_header_mode", "profile_header_percent",
    "profile_footer_mode", "profile_footer_percent",
    "profile_side_content_mode", "profile_side_percent",
    "profile_side_percent_a", "profile_side_percent_b",
    "profile_page_pair_mode", "profile_first_page_variant",
    "ordinary_auto_layout", "ordinary_auto_columns", "ordinary_auto_start_y",
    "ordinary_auto_manual_x", "ordinary_auto_column_width", "ordinary_auto_gutter",
    "ordinary_auto_character_height", "ordinary_auto_row_padding",
    "layout_scale_enabled", "layout_scale_columns", "layout_scale_column_width",
    "layout_scale_gutter", "layout_scale_start_y", "layout_scale_manual_x",
    "layout_scale_character_height", "layout_scale_row_padding",
    "profile_parser_controls_version", "profile_cjk_allow_single_headword",
    "profile_symbol_template_version", "profile_symbol_template_threshold",
    "profile_symbol_templates_json",
    "profile_allow_ordinary_left_edge", "profile_allow_numbered_prefix",
    "profile_allow_marker_prefix", "profile_cjk_allow_bracketed_headword",
    "profile_headword_script_guard_version", "profile_headword_script_guard_enabled",
    "profile_tail_structure_version", "profile_tail_allow_pos", "profile_tail_allow_inflection",
    "profile_tail_allow_variant", "profile_tail_allow_pronunciation", "profile_tail_allow_descriptor",
    "profile_tail_require_selected", "profile_tail_allow_visual_rescue",
    "profile_symbol_inventory_version", "profile_symbol_inventory_enabled",
    "profile_entry_marker_symbols", "profile_bracket_open_symbols",
    "profile_symbol_visual_rescue_enabled", "profile_symbol_lane_required",
    "profile_symbol_lane_tolerance_percent", "profile_symbol_template_mode",
    "profile_symbol_template_group_mode", "profile_cjk_require_left_edge",
    "profile_cjk_brackets_in_body", "profile_cjk_require_visual_evidence",
    "profile_cjk_right_context_enabled", "profile_cjk_right_context_width_percent",
    "paddle_allow_strong_edge_visual_rescue", "paddle_ocr_version",
    "paddle_lens_default_confidence", "paddle_lens_timeout",
)


def profile_validation_changed(previous, current):
    """Invalidate existing representative-page evidence on known input changes."""
    return bool(getattr(previous, "profile_last_validated_pages", None)) and any(
        getattr(previous, name, None) != getattr(current, name, None)
        for name in VALIDATION_SENSITIVE_FIELDS
    )


def validate_refinement_input(name, value):
    """Validate only explicitly edited Y-refinement parameters.

    Runtime has existing clamping/fallback semantics for historical files.
    These checks prevent knowingly storing new ineffective values.
    """
    if name == "paddle_separator_safety_px":
        return validate_separator_safety_px(value)
    ranges = {
        "paddle_separator_search_ratio": (0.05, 0.80),
        "separator_y_max_shift_ratio": (0.0, 1.5),
        "paddle_separator_roi_width_ratio": (10.0, 100.0),
    }
    if name not in ranges:
        return value
    lower, upper = ranges[name]
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"{name} 必须是有效数字，范围{lower:g}–{upper:g}。") from exc
    if not lower <= number <= upper:
        raise ValueError(f"{name} 必须在{lower:g}–{upper:g}之间。")
    return number


# Explicitly reviewed input ranges from the visible Settings Center controls.
# Some runtime paths clamp legacy values for compatibility; new edits must
# not silently store values outside the documented control contract.
QUICK_ONLY_INPUT_BOUNDS = {
    # These controls exist in the compact task menus, not the Settings Center
    # spinner schema. Their historical quick-form guards are now shared.
    "page_section_width": (1, 20, True),
    "crop_preview_font_size": (5, 200, True),
}


REVIEWED_INPUT_BOUNDS = {
    "columns": (1, 12, True),
    "guide_opacity": (0.0, 100.0, False),
    "headword_marker_opacity": (0.0, 100.0, False),
    "illustration_fill_opacity": (0.0, 100.0, False),
    "main_entry_font_size": (5, 200, True),
    "ordinary_right_divisor": (1.0, 5.0, False),
    "whitespace_adjustment": (0, 30, True),
    "upward_ratio": (0.1, 10.0, False),
    "column_track_radius": (0.5, 50.0, False),
    "column_track_block_height": (0.5, 25.0, False),
    "column_track_max_step": (0.5, 50.0, False),
    "paddle_band_left_margin": (0, 5000, True),
    "paddle_header_rule_margin": (0, 1000, True),
    "batch_interval": (0.5, 3600, False),
    "illustration_outline_width": (1, 20, True),
    "illustration_label_border_width": (1, 20, True),
    "illustration_label_font_size": (5, 200, True),
    "paddle_band_width_ratio": (1.0, 100.0, False),
    "paddle_height_ratio": (0.5, 3.0, False),
    "paddle_boldness_ratio": (0.5, 3.0, False),
    "paddle_min_candidate_score": (0.0, 12.0, False),
    "paddle_rec_score_threshold": (0.0, 1.0, False),
    "paddle_alignment_min_similarity": (0.0, 1.0, False),
    "paddle_header_rule_ink_ratio": (0.05, 0.98, False),
    "paddle_max_input_side": (256, 20000, True),
    "paddle_lens_default_confidence": (0.0, 1.0, False),
    # These retain the old absolute spinner limits; geometry-dependent
    # effective windows are described separately, not hard-clamped here.
    "paddle_separator_band_radius": (0, 200, True),
    "paddle_separator_column_margin": (0, 2000, True),
    "darkness_threshold": (0, 765, True),
    "dark_area_percent": (1.0, 100.0, False),
    "row_step_multiplier": (0.5, 3.0, False),
    "white_threshold_high": (0, 1000, True),
    "white_threshold_low": (0, 1000, True),
}


def validate_reviewed_input(name, value):
    """Validate a newly edited value, never silently clamp existing storage."""
    bounds = REVIEWED_INPUT_BOUNDS.get(name, QUICK_ONLY_INPUT_BOUNDS.get(name))
    if bounds is None:
        return value
    lower, upper, integer = bounds
    try:
        numeric = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"{name} 必须为有效数字。") from exc
    if not lower <= numeric <= upper or (integer and not numeric.is_integer()):
        suffix = "的整数" if integer else "的数字"
        raise ValueError(f"{name} 必须为{lower:g}–{upper:g}{suffix}。")
    return int(numeric) if integer else numeric


def validate_white_threshold_order(settings):
    """The old detector swaps inverted endpoints; prevent new ambiguity."""
    if settings.white_threshold_low > settings.white_threshold_high:
        raise ValueError("普通画线白度下限不能高于白度上限。")


def should_reseed_headword_preset(previous, current, profile_key, *, explicit=False):
    """Preset defaults are applied for setup or a deliberate structure change.

    The wizard owns its visible specificity and parser controls. Opening an
    already configured project to edit metadata or its page template must not
    overwrite expert recognition thresholds that are not on the wizard.
    """
    return (
        explicit or not profile_inputs_configured(previous)
        or previous.dictionary_profile_id != profile_key
        or previous.ocr_language != current.ocr_language
    )


def headword_dependency_notes(*, ordinary, numbered, marker, bracket, single,
                              marker_inventory, tail_required, tail_selected,
                              tail_rescue, lane_required, right_context):
    """Describe configured choices, without changing or inferring parser results.

    Intended for explicit Profile controls; legacy version-zero settings may
    still use preset-derived structures until the user commits those controls.
    """
    notes = []
    if not any((ordinary, numbered, marker, bracket, single)):
        notes.append("未选择词头结构；请核对预期识别对象。")
    if marker and not marker_inventory:
        notes.append("独立入口符号集关闭；固定符号词头不能使用该符号集，括号词头不受此开关限制。")
    if ordinary and tail_required and not tail_selected:
        notes.append("普通左缘词要求词后证据，但未选任何词后结构；仅剩强前缀等例外"
                     + ("或已启用的视觉补救。" if tail_rescue else "，请核对是否有意设置。"))
    if not lane_required:
        notes.append("同栏符号位置限制关闭；保存的lane容差不参与该项限制。")
    if not single or not right_context:
        notes.append("大字右侧检测宽度保留；未开启大字单字及右侧辅助检测时不生效。")
    return notes

