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
}
INTEGER_FIELDS = {"profile_cjk_right_context_width_percent"}
