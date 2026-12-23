"""Single offline study allowlist: experimental bounds, not optimal ranges."""

AUTO_FIELDS = ("columns", "start_y", "manual_x", "column_width", "gutter",
               "character_height", "row_padding")
CJK_FLAGS = ("profile_cjk_allow_single_headword", "profile_cjk_allow_bracketed_headword",
             "profile_cjk_require_left_edge", "profile_cjk_brackets_in_body",
             "profile_cjk_require_visual_evidence", "profile_cjk_right_context_enabled")
# Tuple bounds are floats except explicitly integer fields. Bool and enum
# choices remain type-strict; never coerce false or a mode string into a float.
STUDY_RANGES = {
    "paddle_rec_score_threshold": (0.0, 1.0),
    "paddle_min_candidate_score": (0.0, 12.0),
    "paddle_boldness_ratio": (0.5, 3.0),
    "paddle_alignment_min_similarity": (0.0, 1.0),
    "paddle_alignment_y_tolerance_ratio": (0.35, 1.5),
    "separator_y_max_shift_ratio": (0.0, 1.5),
    "ordinary_auto_layout": bool,
    **{"ordinary_auto_"+field: bool for field in AUTO_FIELDS},
    "layout_scale_enabled": bool,
    **{"layout_scale_"+field: bool for field in AUTO_FIELDS},
    "follow_column_deformation": bool,
    "column_track_radius": (0.1, 50.0),
    "column_track_block_height": (0.1, 25.0),
    "column_track_max_step": (0.1, 50.0),
    "analysis_denoise_enabled": bool,
    "analysis_denoise_strength": ("off", "weak", "auto", "strong"),
    **{field: bool for field in CJK_FLAGS},
    "profile_cjk_right_context_width_percent": (30, 200),
    # Conservative offline pixel bounds, not UI percentages or recommended
    # settings. Actual page dimensions and selected layout can override these.
    "columns": (1, 12),
    "start_y": (0, 100000),
    "manual_x": (0, 100000),
    "column_width": (10, 100000),
    "gutter": (0, 100000),
    "character_height": (1, 100000),
    "row_padding": (0, 100000),
    "bottom_y": (0, 100000),
    "crop_to_bottom_y": bool,
    "body_indent": (1, 100000),
    "layout_columns_policy": ("detect", "fixed"),
    "layout_column_separator_mode": ("auto", "present", "absent"),
    "analysis_threshold_mode": ("auto", "otsu", "adaptive", "fixed"),
    "darkness_threshold": (0, 765),
    "paddle_refine_separator_y": bool,
    "paddle_separator_roi_width_ratio": (10.0, 100.0),
    "paddle_separator_column_margin": (0, 100000),
    "separator_y_ink_safe_max_fraction": (0.01, 0.30),
    "separator_y_ink_safe_ink_threshold": (0, 255),
    "separator_y_ink_safe_existing_ink_ratio": (0.0, 0.20),
    "separator_y_ink_safe_gap_ink_ratio": (0.0, 0.10),
    "white_threshold_high": (0, 1000),
    "white_threshold_low": (0, 1000),
    "upward_ratio": (0.1, 10.0),
    "ordinary_right_divisor": (1.0, 20.0),
    "whitespace_adjustment": (0, 100),
    "dark_area_percent": (1.0, 100.0),
    "paddle_band_width_ratio": (1.0, 100.0),
    "paddle_band_left_margin": (0, 1000),
    "paddle_left_tolerance": (0, 1000),
    "paddle_height_ratio": (0.1, 5.0),
    "paddle_gap_ratio": (0.0, 5.0),
    "paddle_auto_header_rule": bool,
    "paddle_header_search_height": (1, 10000),
    "paddle_header_rule_ink_ratio": (0.05, 0.98),
    "paddle_header_rule_margin": (0, 1000),
    "paddle_separator_search_ratio": (0.05, 0.80),
    "paddle_separator_band_radius": (0, 100),
    "paddle_separator_safety_px": (0, 100),
}
INTEGER_FIELDS = {"profile_cjk_right_context_width_percent", *AUTO_FIELDS,
                  "bottom_y", "body_indent", "darkness_threshold",
                  "paddle_separator_column_margin", "separator_y_ink_safe_ink_threshold",
                  "white_threshold_high", "white_threshold_low", "whitespace_adjustment",
                  "paddle_band_left_margin", "paddle_left_tolerance", "paddle_header_search_height",
                  "paddle_header_rule_margin", "paddle_separator_band_radius", "paddle_separator_safety_px"}

# Historical paddle_* names include shared geometry/refinement controls.
# Those must remain testable in ordinary drawing.
SHARED_REFINEMENT_FIELDS = frozenset({
    "paddle_refine_separator_y", "paddle_separator_roi_width_ratio",
    "paddle_separator_column_margin", "paddle_separator_search_ratio",
    "paddle_separator_band_radius", "paddle_separator_safety_px",
})
OCR_ONLY_FIELDS = frozenset(
    field for field in STUDY_RANGES if field.startswith("paddle_")
    and field not in SHARED_REFINEMENT_FIELDS
)
# Profile CJK rules are retained as previously restricted by the study
# protocol; ordinary CJK consumers require a separate coverage audit.
OCR_ONLY_FIELDS = OCR_ONLY_FIELDS | frozenset(CJK_FLAGS) | {
    "profile_cjk_right_context_width_percent"
}


# These values are expressed in the saved AppSettings units. In particular,
# the Settings Center's percentage editors convert these fields to integers
# before assignment; the offline runner deliberately does NOT convert again.
# The mapping names the denominator of the *UI* percentage, not a study
# parameter range or the eventual adaptive geometry.
UI_PERCENT_TO_SOURCE_PX = {
    "start_y": "image_height",
    "manual_x": "image_width",
    "column_width": "image_width",
    "gutter": "image_width",
    "character_height": "image_height",
    "row_padding": "image_height",
    "body_indent": "image_width",
    "paddle_header_search_height": "image_height",
    "paddle_left_tolerance": "configured_column_width",
}

SOURCE_PIXEL_FIELDS = frozenset(UI_PERCENT_TO_SOURCE_PX) | {
    "bottom_y", "whitespace_adjustment", "paddle_band_left_margin",
    "paddle_header_rule_margin", "paddle_separator_column_margin",
    "paddle_separator_band_radius", "paddle_separator_safety_px",
}

# Native percentage settings are distinct from the converted fields above.
# Fractional proportions are not percentages either (e.g. 0.045 = 4.5%).
NATIVE_PERCENT_FIELDS = {
    "column_track_radius": "current_column_width",
    "column_track_block_height": "effective_body_height",
    "column_track_max_step": "tracking_block_height",
    "paddle_band_width_ratio": "current_column_width",
    "paddle_separator_roi_width_ratio": "column_width",
    "profile_cjk_right_context_width_percent": "glyph_or_run_height",
    "dark_area_percent": "candidate_region",
}
FRACTION_FIELDS = frozenset({
    "paddle_rec_score_threshold", "paddle_alignment_min_similarity",
    "paddle_header_rule_ink_ratio", "separator_y_ink_safe_existing_ink_ratio",
    "separator_y_ink_safe_gap_ink_ratio",
})
LINE_HEIGHT_FIELDS = frozenset({
    "separator_y_max_shift_ratio", "paddle_separator_search_ratio",
    "separator_y_ink_safe_max_fraction", "paddle_alignment_y_tolerance_ratio",
})


# Source-reviewed branch scope notes. These are not global disabling rules:
# other paths may read the same saved value (especially the shared paddle_* keys).
STUDY_SCOPE_NOTES = {
    **{"ordinary_auto_" + field: "Configured per-page adaptation child; master ordinary_auto_layout controls that adaptation path."
       for field in AUTO_FIELDS},
    **{"layout_scale_" + field: "Allow this field to use downsampled Layout estimate; actual downsample depends on source size, transform and environment override."
       for field in AUTO_FIELDS},
    "layout_scale_enabled": "Project opt-in for size-aware Layout downsample; environment can override, nonidentity transform bypasses.",
    **{key: "Column tracking controls used on enabled follow-column path; not proof of a change in final geometry."
       for key in ("column_track_radius", "column_track_block_height", "column_track_max_step")},
    "analysis_denoise_strength": "Shared analysis denoise requires master enabled and strength other than off; Layout-specific denoise is separate.",
    "paddle_refine_separator_y": "Controls automatic shared valley and white-gap refinement, not active existing-PDIC ink-top refinement.",
    "separator_y_max_shift_ratio": "Manual maximum shift rounds by effective line height; zero disables manual movement, not all automatic paths.",
    "paddle_separator_search_ratio": "Manual observation radius is at least 2px and combined with maximum movement; page bounds also clip.",
    "paddle_separator_safety_px": "Manual clearance is at least 1px; 0 and 1 are equivalent there, not necessarily in automatic OCR.",
    "paddle_separator_roi_width_ratio": "Manual anchor width capped by line height and remaining column; final full-column check is separate.",
    "paddle_separator_band_radius": "Manual only tests positive versus zero for one-row bridging; automatic smoothing has its own radius.",
    "paddle_separator_column_margin": "Manual exclusion capped at 10% per side; automatic analysis ROI caps at 25% per side before fallback.",
    **{key: "Automatic shared white-gap check; inactive there when paddle_refine_separator_y is false; not consumed by manual ink-top leaf."
       for key in ("separator_y_ink_safe_max_fraction", "separator_y_ink_safe_ink_threshold",
                   "separator_y_ink_safe_existing_ink_ratio", "separator_y_ink_safe_gap_ink_ratio")},
    **{key: "OCR header_cutoff returns without using this input when paddle_auto_header_rule is false."
       for key in ("paddle_header_search_height", "paddle_header_rule_ink_ratio", "paddle_header_rule_margin")},
}


def describe_study_parameters():
    """Machine-readable input contract, not a recommendation or UI validator."""
    result = {}
    for key, spec in STUDY_RANGES.items():
        if spec is bool:
            row = {"type": "boolean", "choices": [False, True]}
        elif isinstance(spec[0], str):
            row = {"type": "string", "choices": list(spec)}
        else:
            row = {"type": "integer" if key in INTEGER_FIELDS else "number",
                   "minimum": spec[0], "maximum": spec[1]}
            if key in SOURCE_PIXEL_FIELDS:
                row["unit"] = "source_px"
            elif key in NATIVE_PERCENT_FIELDS:
                row.update(unit="percent", denominator=NATIVE_PERCENT_FIELDS[key])
            elif key in FRACTION_FIELDS:
                row["unit"] = "fraction_0_to_1"
            elif key in LINE_HEIGHT_FIELDS:
                row["unit"] = "line_height_multiple"
            elif key == "columns":
                row["unit"] = "count"
            elif key == "darkness_threshold":
                row["unit"] = "rgb_sum"
            elif key == "separator_y_ink_safe_ink_threshold":
                row["unit"] = "grayscale"
            else:
                row["unit"] = "native_setting"
            if key in UI_PERCENT_TO_SOURCE_PX:
                row["ui_percent_denominator"] = UI_PERCENT_TO_SOURCE_PX[key]
        if key in STUDY_SCOPE_NOTES:
            row["scope_note"] = STUDY_SCOPE_NOTES[key]
        result[key] = row
    return result


if __name__ == "__main__":
    import json
    print(json.dumps({
        "format": "picture-capture-study-parameter-contract-v1",
        "input_space": "persisted_app_settings",
        "bounds": "experimental guardrails, not recommended or UI bounds",
        "parameters": describe_study_parameters(),
    }, indent=2, ensure_ascii=True, allow_nan=False))
