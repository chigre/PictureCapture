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
