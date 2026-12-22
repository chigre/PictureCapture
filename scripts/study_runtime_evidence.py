"""Offline, scoped observation of actual detector calls (not a production trace).

Record rounded diagnostic values as reported, and label source-derived limits
as derived. No global logging, persistence, OCR text or per-row identity joins.
Missing sites mean not observed, not proof of a dead setting.
"""
from __future__ import annotations

from collections import Counter
import hashlib
from contextlib import ExitStack, contextmanager
import json
from unittest.mock import patch

from study_parameter_schema import AUTO_FIELDS, CJK_FLAGS, STUDY_RANGES

FIELDS = tuple(STUDY_RANGES)


class RuntimeEvidence:
    def __init__(self):
        self.values = {key: Counter() for key in FIELDS}
        self.outcomes = Counter()

    def observe(self, field, site, value, *, evidence="observed"):
        key = json.dumps({"site": site, "value": value, "evidence": evidence},
                         sort_keys=True, allow_nan=False)
        self.values[field][key] += 1

    def filter_result(self, settings, engine, rows):
        self.outcomes["filter_calls:"+engine] += 1
        # An empty returned pool does not distinguish empty input from every
        # merged line being below threshold. Retain that uncertainty.
        if not rows:
            self.outcomes["filter_empty:"+engine] += 1
            return
        normal = [r for r in rows if "meta" not in r and
                  r.get("parser_stage") != "chinese_visual_projection_rescue"]
        self.outcomes["filter_normal_rows:"+engine] += len(normal)
        if not normal:
            return
        meta = next((r["meta"] for r in rows if "meta" in r), {})
        if "left_limit_band_x" in meta:
            self.observe("paddle_left_tolerance", engine+":reported_left_limit",
                         int(meta["left_limit_band_x"]), evidence="observed_return")
            self.observe("paddle_band_left_margin", engine+":reported_left_limit",
                         int(meta["left_limit_band_x"]), evidence="observed_return")
        # These two gates are not exported as exact primitive decisions in
        # legacy diagnostics. Never infer them from rounded height/gap values.
        for field in ("paddle_height_ratio", "paddle_gap_ratio"):
            if hasattr(settings, field):
                self.observe(field, engine+":candidate_gate_input",
                             float(getattr(settings, field)), evidence="call_input_with_rows")
        self.observe("paddle_rec_score_threshold", engine+":post_merge_confidence",
                     float(settings.paddle_rec_score_threshold), evidence="call_input_with_rows")
        self.observe("paddle_min_candidate_score", engine+":ordinary_score_gate",
                     float(settings.paddle_min_candidate_score), evidence="call_input_with_rows")
        self.observe("paddle_boldness_ratio", engine+":ordinary_bold_cue",
                     float(settings.paddle_boldness_ratio), evidence="call_input_with_rows")
        for row in normal:
            f = row.get("features", {}) or {}
            single, bracketed = bool(f.get("cjk_single_visual")), bool(f.get("cjk_bracketed"))
            if single or bracketed:
                self.outcomes[engine+":cjk_candidate_rows"] += 1
                relevant = ["profile_cjk_require_left_edge"]
                if single:
                    relevant.extend(("profile_cjk_allow_single_headword",
                                     "profile_cjk_require_visual_evidence",
                                     "profile_cjk_right_context_enabled"))
                if bracketed:
                    relevant.extend(("profile_cjk_allow_bracketed_headword",
                                     "profile_cjk_brackets_in_body"))
                for field in relevant:
                    self.observe(field, engine+":cjk_candidate_input", bool(getattr(settings, field)),
                                 evidence="call_input_with_relevant_rows")
                for key in ("cjk_single_prominent", "cjk_single_strong_visual",
                            "cjk_single_sparse_context_rescue", "cjk_bracket_extra_required",
                            "cjk_bracket_visual_supported"):
                    if f.get(key) is True:
                        self.outcomes[engine+":"+key] += 1
            for field, key in (
                ("paddle_rec_score_threshold", "visual_rescue_confidence_threshold"),
                ("paddle_boldness_ratio", "visual_rescue_boldness_threshold"),
            ):
                if key in f:
                    self.observe(field, engine+":visual_rescue:"+str(f.get("visual_rescue_threshold_source")),
                                 f[key], evidence="reported_rounded")
            for key in ("ordinary_accept", "forced_accept", "cjk_single_accept"):
                if f.get(key) is True:
                    self.outcomes[engine+":"+key] += 1
            if row.get("reject_reason"):
                self.outcomes[engine+":reject:"+str(row["reject_reason"])] += 1
            ref = row.get("separator_refinement", {}) or {}
            if ref.get("reason"):
                self.outcomes[engine+":refinement:"+str(ref["reason"])] += 1

    def auto_layout_result(self, settings, current, applied):
        enabled = bool(settings.ordinary_auto_layout)
        self.observe("ordinary_auto_layout", "ordinary_auto:master", enabled, evidence="call_input")
        self.observe("ordinary_auto_layout", "ordinary_auto:applied_fields",
                     dict(sorted(applied.items())), evidence="observed_return")
        for field in AUTO_FIELDS:
            switch = "ordinary_auto_"+field
            selected = bool(getattr(settings, switch))
            self.observe(switch, "ordinary_auto:field_result", {
                "selected": selected, "master": enabled,
                "applied": field in applied, "value": getattr(current, field),
            }, evidence="observed_return")
            if enabled and selected and field not in applied:
                self.outcomes["ordinary_auto:selected_not_applied:"+field] += 1
        self.outcomes["ordinary_auto_calls"] += 1
        for field in AUTO_FIELDS:
            self.observe(field, "ordinary_auto:returned_base_value", getattr(current, field),
                         evidence="observed_return")

    def scale_result(self, settings, estimate, factor):
        self.observe("layout_scale_enabled", "layout_scale:actual_factor", float(factor),
                     evidence="observed_return")
        self.outcomes["layout_scale_calls"] += 1
        if factor == 1.0:
            return
        for field in AUTO_FIELDS:
            name = "layout_scale_"+field
            self.observe(name, "layout_scale:returned_field", {
                "selected": bool(getattr(settings, name)), "value": getattr(estimate, field),
            }, evidence="observed_return")
        self.outcomes["layout_scale_reduced_calls"] += 1
        for field in AUTO_FIELDS:
            self.observe(field, "layout_scale:returned_base_value", getattr(estimate, field),
                         evidence="observed_return")

    def tracking_result(self, settings, dimensions):
        for field, value in zip(("column_track_radius", "column_track_block_height",
                                 "column_track_max_step"), dimensions):
            self.observe(field, "column_tracking:analysis_pixels", int(value),
                         evidence="observed_return")

    def denoise_mode(self, mode):
        for field in ("analysis_denoise_enabled", "analysis_denoise_strength"):
            self.observe(field, "denoise:resolved_mode", str(mode), evidence="observed_return")

    def denoise_result(self, profile):
        values = {"requested": profile.requested, "effective_scale": profile.effective_scale,
                  "local5_limit": profile.local5_limit, "local11_limit": profile.local11_limit,
                  "directional_limit": profile.directional_limit, "near_text_limit": profile.near_text_limit}
        for field in ("analysis_denoise_enabled", "analysis_denoise_strength"):
            self.observe(field, "denoise:actual_profile", values, evidence="observed_return")
        self.outcomes["denoise_compute_calls"] += 1
        self.outcomes["denoise_removed_pixel_occurrences"] += profile.removed_pixels

    def cjk_context(self, metrics):
        self.observe("profile_cjk_right_context_enabled", "cjk_context:enabled",
                     bool(metrics["enabled"]), evidence="observed_return")
        self.outcomes["cjk_context_calls"] += 1
        if metrics["available"]:
            self.observe("profile_cjk_right_context_width_percent", "cjk_context:sampled_width", {
                "effective_percent": metrics["width_percent"], "width_px": metrics["width_px"],
            }, evidence="observed_return")
            self.outcomes["cjk_context_available"] += 1
        else:
            self.outcomes["cjk_context_unavailable"] += 1

    def confidence_pool(self, engine, threshold, before, rows):
        """The final repair output immediately precedes the confidence filter.

        An empty result after a nonempty repair pool means no line survived.
        Normal nonempty returns include meta.line_count, before CJK projection
        rescue can rewrite or append diagnostics. Never infer from row count.
        """
        self.outcomes["confidence_pool_calls:"+engine] += 1
        self.outcomes["confidence_lines_before:"+engine] += before
        meta = next((row["meta"] for row in rows if "meta" in row), {})
        after = meta.get("line_count") if rows else 0
        if type(after) is not int or not 0 <= after <= before:
            self.outcomes["confidence_pool_unresolved:"+engine] += 1
            return
        self.outcomes["confidence_lines_after:"+engine] += after
        self.outcomes["confidence_lines_removed:"+engine] += before - after
        if before:
            self.observe("paddle_rec_score_threshold", engine+":confidence_filter_nonempty_input",
                         float(threshold), evidence="observed_repair_pool_and_filter_result")
            if not after:
                self.outcomes["confidence_all_filtered:"+engine] += 1
        else:
            self.outcomes["confidence_no_input:"+engine] += 1

    def visual_gate(self, thresholds):
        """Only invoked by the actual rescue owner after its semantic guards."""
        source = str(thresholds["source"])
        self.outcomes["visual_rescue_numeric_gate_calls"] += 1
        for field, key in (("paddle_rec_score_threshold", "confidence"),
                           ("paddle_boldness_ratio", "boldness")):
            self.observe(field, "visual_rescue_reached:"+source, float(thresholds[key]),
                         evidence="observed_threshold_resolver_result")

    def pairing_result(self, tolerance, similarity, pairs, *, fuzzy_scores=None):
        self.outcomes["local_pairing_calls"] += 1
        # These are the actual call arguments, and the documented formula
        # from the pairing owner. They are not a count of evaluated edges.
        self.observe("paddle_alignment_y_tolerance_ratio", "local_pairing:base_px",
                     int(tolerance), evidence="call_input")
        self.observe("paddle_alignment_y_tolerance_ratio", "local_pairing:window_px",
                     max(1., tolerance*2.5), evidence="derived_from_call")
        self.observe("paddle_alignment_min_similarity", "local_pairing:fuzzy_score_floor",
                     max(.34, similarity*.76), evidence="derived_from_call")
        if fuzzy_scores is not None:
            self.outcomes["local_fuzzy_scored_edges"] += len(fuzzy_scores)
            cutoff = max(.34, similarity*.76)
            self.outcomes["local_fuzzy_eligible_edges"] += sum(score >= cutoff for score in fuzzy_scores)
            if fuzzy_scores:
                self.observe("paddle_alignment_min_similarity", "local_pairing:fuzzy_gate_reached",
                             cutoff, evidence="derived_from_observed_scored_edges")
            else:
                self.outcomes["local_pairing_no_fuzzy_edges"] += 1
        for row in pairs:
            self.outcomes["pair:"+str(row.get("alignment_method", ""))] += 1

    def fusion_call(self, ordinary, ocr, settings, review):
        self.outcomes["fusion_calls"] += 1
        if not ordinary or (not ocr and not review):
            self.outcomes["fusion_early_return"] += 1
            return
        height = max(2, int(round(float(getattr(settings, "character_height", 26) or 26))))
        try:
            ratio = float(getattr(settings, "paddle_alignment_y_tolerance_ratio", .45) or .45)
        except (TypeError, ValueError):
            ratio = .45
        ratio = max(.25, min(.55, ratio))
        self.observe("paddle_alignment_y_tolerance_ratio", "combined_fusion:base_px",
                     max(4, round(height*ratio)), evidence="derived_from_call")
        self.observe("paddle_alignment_y_tolerance_ratio", "combined_fusion:single_cjk_px",
                     max(4, round(height*ratio), round(height*.55)), evidence="derived_from_call")

    def layout_result(self, diagnostics):
        self.outcomes["layout_adapter_calls"] += 1
        for row in diagnostics:
            if row.get("error"):
                self.outcomes["layout_adapter_error"] += 1
            if "max_move" in row:
                self.observe("separator_y_max_shift_ratio", "layout_adapter:max_move_px",
                             row["max_move"], evidence="reported")
                if row.get("clamped"):
                    self.outcomes["layout_adapter_clamped"] += 1
                if "protected_stroke_max_y" in row:
                    self.outcomes["layout_adapter_protected_stroke"] += 1

    def final_geometry(self, geometry):
        # Returned shared geometry, not proof that a specific nominal setting
        # caused it. Canonical geometry must not be confused with source XY.
        starts = [int(x) for x in geometry.column_starts]
        widths = [int(x) for x in geometry.column_widths]
        values = {
            "columns": len(starts), "layout_columns_policy": len(starts),
            "manual_x": starts, "column_width": widths,
            "gutter": [b-a-w for a,b,w in zip(starts, starts[1:], widths)],
            "start_y": int(geometry.top), "bottom_y": int(geometry.bottom),
            "crop_to_bottom_y": int(geometry.bottom),
            "layout_column_separator_mode": {"starts": starts, "widths": widths},
        }
        for field, value in values.items():
            self.observe(field, "detector:returned_canonical_geometry", value,
                         evidence="observed_return")

    def ink_mask_result(self, gray, settings, mask):
        import numpy as np
        mode = str(getattr(settings, "analysis_threshold_mode", "auto") or "auto").strip().lower()
        self.observe("analysis_threshold_mode", "layout_mask:mode", mode, evidence="call_input")
        signature = {"shape": list(mask.shape), "ink_pixels": int(np.count_nonzero(mask)),
                     "mask_sha256": hashlib.sha256(np.packbits(mask).tobytes()).hexdigest()}
        self.observe("analysis_threshold_mode", "layout_mask:result", signature,
                     evidence="observed_return")
        if mode == "fixed":
            threshold = min(255, max(0, int(round(float(settings.darkness_threshold)/3.0))))
            self.observe("darkness_threshold", "layout_mask:fixed_gray_threshold", threshold,
                         evidence="derived_from_call")
            self.observe("darkness_threshold", "layout_mask:result", signature,
                         evidence="observed_return")
        self.outcomes["layout_mask_calls"] += 1

    def separator_roi_result(self, bounds):
        value = [int(x) for x in bounds]
        for field in ("paddle_separator_roi_width_ratio", "paddle_separator_column_margin"):
            self.observe(field, "separator_roi:returned_bounds", value, evidence="observed_return")

    def gap_result(self, original_y, result, kwargs):
        refined, details = result
        reason = str(details.get("gap_reason", "unknown"))
        self.outcomes["ink_gap:" + reason] += 1
        self.observe("paddle_refine_separator_y", "ink_gap:guard_called", True,
                     evidence="call_input")
        # Fraction/window is only known as configured at this seam.
        # An out-of-window early return is not a measured ink comparison.
        self.observe("separator_y_ink_safe_max_fraction", "ink_gap:input_fraction",
                     float(kwargs.get("max_fraction", .25)), evidence="call_input")
        if "original_ink_fraction" not in details:
            return
        value = {"reason": reason, "shift_px": int(refined)-int(original_y),
                 "original_ink_fraction": details["original_ink_fraction"]}
        for field, key, default in (
            ("separator_y_ink_safe_ink_threshold", "ink_threshold", 185),
            ("separator_y_ink_safe_existing_ink_ratio", "existing_ink_ratio", .045),
            ("separator_y_ink_safe_max_fraction", "max_fraction", .25),
        ):
            self.observe(field, "ink_gap:reached_input", kwargs.get(key, default),
                         evidence="call_input_with_rows")
            self.observe(field, "ink_gap:returned_result", value, evidence="observed_return")
        if reason != "already_ink_safe":
            self.observe("separator_y_ink_safe_gap_ink_ratio", "ink_gap:reached_input",
                         kwargs.get("gap_ink_ratio", .02), evidence="call_input_with_rows")
            self.observe("separator_y_ink_safe_gap_ink_ratio", "ink_gap:returned_result",
                         value, evidence="observed_return")

    def vb_separator_result(self, candidate_y, kwargs, result, brightness_calls, fallback_calls):
        y, details = result
        reason = str(details.get("reason", "unknown"))
        self.outcomes["vb_separator:"+reason] += 1
        if "span" not in details:
            return
        span = int(details["span"])
        self.observe("ordinary_right_divisor", "vb_separator:actual_span", span,
                     evidence="observed_return")
        self.observe("upward_ratio", "vb_separator:returned_result", {
            "reason": reason, "offset": None if y is None else int(y)-int(candidate_y)
        }, evidence="observed_return")
        self.observe("upward_ratio", "vb_separator:nominal_upward_px",
                     max(1, round(max(1, int(kwargs["row_height"]))/max(.1, float(kwargs["upward_ratio"])))),
                     evidence="derived_from_call")
        self.observe("darkness_threshold", "vb_separator:fixed_dark_limit",
                     max(0, min(765, int(kwargs["darkness_threshold"]))),
                     evidence="call_input_with_rows")
        # White thresholds are sorted in the owner. Method 1 normally
        # bypasses both; its optional extra-white probe uses only high.
        low, high = sorted(max(0, min(1000, int(kwargs[k])))
                           for k in ("white_threshold_low", "white_threshold_high"))
        if brightness_calls or fallback_calls:
            self.observe("white_threshold_high", "vb_separator:sorted_high", high,
                         evidence="derived_from_call")
        if fallback_calls:
            self.outcomes["vb_brightness_fallback_calls"] += 1
            self.observe("white_threshold_low", "vb_separator:sorted_low", low,
                         evidence="derived_from_call")
            for field in ("white_threshold_high", "white_threshold_low"):
                self.observe(field, "vb_separator:fallback_result", {
                    "reason": reason, "threshold": details.get("threshold"),
                    "offset": None if y is None else int(y)-int(candidate_y)
                }, evidence="observed_return")
        if brightness_calls:
            self.outcomes["vb_extra_white_probe_calls"] += brightness_calls
            self.observe("whitespace_adjustment", "vb_separator:extra_white_rows",
                         int(details.get("extra_white_rows", 0)), evidence="observed_return")
        if fallback_calls:
            self.observe("whitespace_adjustment", "vb_separator:fallback_result",
                         {"reason":reason,"offset":None if y is None else int(y)-int(candidate_y)},
                         evidence="observed_return")

    def band_result(self, settings, source_width, result):
        band, top, margin = result
        signature = {"size": list(band.size), "top": int(top),
                     "left_margin": int(margin)}
        self.observe("paddle_band_left_margin", "ocr_band:actual_margin", int(margin),
                     evidence="observed_return")
        # Explicit-width separator sampling bypasses the recognition ratio.
        if source_width is None:
            self.observe("paddle_band_width_ratio", "ocr_band:returned_size",
                         list(band.size), evidence="observed_return")
            self.outcomes["ocr_recognition_band_calls"] += 1
        else:
            self.outcomes["ocr_explicit_width_band_calls"] += 1
        self.observe("paddle_band_left_margin", "ocr_band:returned_geometry",
                     signature, evidence="observed_return")

    def header_result(self, gray, settings, ratio, result):
        enabled = bool(settings.paddle_auto_header_rule)
        self.observe("paddle_auto_header_rule", "ocr_header:returned_cutoff",
                     int(result), evidence="observed_return")
        if not enabled or gray.size == 0:
            return
        search_height = min(gray.shape[0], max(1, round(settings.paddle_header_search_height*ratio)))
        self.observe("paddle_header_search_height", "ocr_header:search_height",
                     int(search_height), evidence="derived_from_call")
        if search_height <= 1:
            return
        self.observe("paddle_header_rule_ink_ratio", "ocr_header:effective_ratio",
                     min(.98,max(.05,float(settings.paddle_header_rule_ink_ratio))),
                     evidence="derived_from_call")
        for field in ("paddle_header_search_height","paddle_header_rule_ink_ratio"):
            self.observe(field, "ocr_header:returned_cutoff", int(result),
                         evidence="observed_return")
        if result > 0:
            self.observe("paddle_header_rule_margin", "ocr_header:returned_cutoff",
                         int(result), evidence="observed_return")

    def valley_result(self, result):
        _, details = result
        # Actual normal valley diagnostics, not shared wrapper defaults or
        # the separate fixed-window adaptive CJK branch.
        for field, key in (("paddle_separator_search_ratio","search_radius"),
                           ("paddle_separator_band_radius","band_radius")):
            if key in details:
                self.observe(field, "ocr_valley:"+key, int(details[key]),
                             evidence="observed_return")

    def adaptive_result(self, result):
        _, details = result
        if "safety_pixels" in details:
            self.observe("paddle_separator_safety_px", "cjk_adaptive:effective_safety_px",
                         int(details["safety_pixels"]), evidence="observed_return")

    def export(self):
        return {"format": "picture-capture-runtime-evidence-v1",
                "fields": {field: [{**json.loads(key), "count": count}
                                  for key, count in sorted(values.items())]
                           for field, values in self.values.items()},
                "outcomes": dict(sorted(self.outcomes.items())),
                "limitations": [
                    "Scoped call and diagnostic observation, not exhaustive dataflow or proof of causal sensitivity.",
                    "Derived pairing/fusion limits are calculated from actual call arguments; exact anchors bypass fuzzy score floor.",
                    "Ordinary candidate gates have independent CJK/user-rule paths. Observed final repair pool and line_count distinguish no input from all filtered; unresolved calls stay explicit.",
                    "Reached visual-rescue threshold resolver and fuzzy scoring callbacks are separate from reported/derived configuration values.",
                    "Maximum shift ratio is not a universal OCR movement bound; existing-PDic refinement is outside this capture.",
                    "Layout adapter diagnostics add measurement overhead; runtime is instrumented detector wall time.",
                    "Auto/scale/tracking/denoise/context evidence records selected call returns only; cache hits, disabled branches and other consumers may not be observed.",
                    "CJK candidate flags are contextual inputs, not proof every acceptance predicate executed; pixel occurrence counts may include multiple calls.",
                ]}


@contextmanager
def observe_runtime():
    from picture_capture import paddle_headwords_core as core
    from picture_capture import processing
    from picture_capture.quality import detection_entry_fusion
    from picture_capture.ocr import visual_rescue_policy
    from picture_capture.ordinary import auto_layout_policy
    from picture_capture.layout import scale_experiment
    from picture_capture.geometry import column_tracking_math, column_path_tracking
    from picture_capture.preprocess import analysis_image
    from picture_capture.layout import detector_legacy
    from picture_capture.ocr import boundary_measurements
    from picture_capture.refinement import ink_safe_separator, separator_y
    from picture_capture.ordinary import legacy_separator_search, legacy_brightness_sampling
    from picture_capture.ocr import column_band_sampling, cjk_recovery

    evidence = RuntimeEvidence()
    original_filter = core.filter_headword_records
    original_pair = core._pair_ocr_candidates
    original_repair = core._repair_multiline_headword_state_machine
    original_pair_score = core._candidate_pair_score
    original_visual_rescue = visual_rescue_policy.ordinary_strong_edge_visual_rescue
    original_layout = processing.refined_layout_entry_y_by_line
    original_fusion = detection_entry_fusion.fuse_detection_entries
    original_auto = auto_layout_policy.ordinary_page_layout_settings
    original_scale = scale_experiment.detect_at_scale
    original_dimensions = column_tracking_math._column_tracking_dimensions
    original_paths = column_path_tracking.estimate_column_paths
    original_denoise_mode = analysis_image.resolve_denoise_strength
    original_denoise = analysis_image.adaptive_speck_remove_mask
    original_context = core._cjk_right_context_metrics
    original_mask = detector_legacy._analysis_ink_mask
    original_roi = boundary_measurements.separator_analysis_x_bounds
    original_gap = ink_safe_separator.refine_to_verified_white_gap
    original_shared_refine = separator_y.refine_separator_y
    original_vb_separator = legacy_separator_search.find_separator_y
    original_vb_support = legacy_brightness_sampling.legacy_is_point
    original_band = column_band_sampling.unwrap_column_band_impl
    original_header = boundary_measurements.header_cutoff
    original_valley = cjk_recovery.refine_separator_y
    original_adaptive = cjk_recovery.refine_separator_y_adaptive

    def vb_separator_call(rgb_sum, candidate_x, candidate_y, **kwargs):
        brightness_calls = fallback_calls = 0
        row_fn = kwargs["row_brightness_fn"]
        scores_fn = kwargs["brightness_scores_fn"]
        def row_call(*args, **kw):
            nonlocal brightness_calls
            brightness_calls += 1
            return row_fn(*args, **kw)
        def scores_call(*args, **kw):
            nonlocal fallback_calls
            fallback_calls += 1
            return scores_fn(*args, **kw)
        result = original_vb_separator(rgb_sum, candidate_x, candidate_y,
            **{**kwargs,"row_brightness_fn":row_call,"brightness_scores_fn":scores_call})
        evidence.vb_separator_result(candidate_y, kwargs, result, brightness_calls, fallback_calls)
        return result

    def vb_support_call(rgb_sum, x, y, area_x, area_y, max_brightness_percent, **kwargs):
        result = original_vb_support(rgb_sum, x, y, area_x, area_y,
                                     max_brightness_percent, **kwargs)
        evidence.observe("body_indent", "vb_support:sample_dimensions",
                         [int(area_x),int(area_y)], evidence="call_input")
        evidence.observe("dark_area_percent", "vb_support:threshold",
                         float(max_brightness_percent), evidence="call_input")
        evidence.observe("dark_area_percent", "vb_support:returned_gate",
                         bool(result), evidence="observed_return")
        return result

    def band_call(image, geometry, column, settings, source_width=None, **kwargs):
        result = original_band(image, geometry, column, settings, source_width, **kwargs)
        evidence.band_result(settings, source_width, result)
        return result

    def header_call(gray, settings, ratio, **kwargs):
        result = original_header(gray, settings, ratio, **kwargs)
        evidence.header_result(gray, settings, ratio, result)
        return result

    def valley_call(*args, **kwargs):
        result = original_valley(*args, **kwargs)
        evidence.valley_result(result)
        return result

    def adaptive_call(*args, **kwargs):
        result = original_adaptive(*args, **kwargs)
        evidence.adaptive_result(result)
        return result

    def mask_call(gray, settings):
        result = original_mask(gray, settings)
        evidence.ink_mask_result(gray, settings, result)
        return result

    def roi_call(width, settings, pixel_scale=1.0):
        result = original_roi(width, settings, pixel_scale)
        evidence.separator_roi_result(result)
        return result

    def gap_call(gray, original_y, coarse_y, line_height, **kwargs):
        result = original_gap(gray, original_y, coarse_y, line_height, **kwargs)
        evidence.gap_result(original_y, result, kwargs)
        return result

    def shared_refine_call(gray, coarse_y, line_height, settings, *args, **kwargs):
        result = original_shared_refine(gray, coarse_y, line_height, settings, *args, **kwargs)
        evidence.observe("paddle_refine_separator_y", "shared_refine:enabled",
                         bool(result[1].get("enabled", True)), evidence="call_input")
        evidence.observe("paddle_refine_separator_y", "shared_refine:returned_shift",
                         int(result[0])-int(coarse_y), evidence="observed_return")
        return result

    def auto_call(image, settings, **kwargs):
        result = original_auto(image, settings, **kwargs)
        evidence.auto_layout_result(settings, *result)
        return result

    def scale_call(image, settings, backend, detector):
        result = original_scale(image, settings, backend, detector)
        evidence.scale_result(settings, *result)
        return result

    def dimension_call(column_width, body_height, settings):
        result = original_dimensions(column_width, body_height, settings)
        evidence.tracking_result(settings, result)
        return result

    def paths_call(analysis, scale, starts_analysis, widths_analysis, top_analysis,
                   bottom_analysis, settings, geometry_to_analysis, *, deps):
        result = original_paths(analysis, scale, starts_analysis, widths_analysis, top_analysis,
                                bottom_analysis, settings, geometry_to_analysis, deps=deps)
        evidence.observe("follow_column_deformation", "column_tracking:enabled",
                         bool(settings.follow_column_deformation), evidence="call_input")
        evidence.outcomes["column_path_calls"] += 1
        evidence.outcomes["column_path_anchor_occurrences"] += sum(len(path.points) for path in result)
        # Capture actual path geometry separately from a changed checkbox.
        # Hash the ordered path points instead of storing all page coordinates.
        import hashlib
        payload = json.dumps([path.points for path in result], separators=(",", ":"), allow_nan=False)
        evidence.observe("follow_column_deformation", "column_tracking:path_digest",
                         hashlib.sha256(payload.encode("utf-8")).hexdigest(), evidence="observed_return")
        return result

    def denoise_mode_call(settings=None):
        result = original_denoise_mode(settings)
        evidence.denoise_mode(result)
        return result

    def denoise_call(ink_mask, *, strength="auto"):
        result = original_denoise(ink_mask, strength=strength)
        evidence.denoise_result(result[1])
        return result

    def context_call(*args, **kwargs):
        result = original_context(*args, **kwargs)
        evidence.cjk_context(result)
        return result

    def filter_call(records, band, source_top, source_column_x, settings, *args, **kwargs):
        # engine_name is the third optional positional argument.
        engine = str(kwargs.get("engine_name", args[2] if len(args) > 2 else "paddle"))
        repaired_counts = []

        def repair_call(*a, **k):
            repaired = original_repair(*a, **k)
            repaired_counts.append(len(repaired))
            return repaired

        with patch.object(core, "_repair_multiline_headword_state_machine", repair_call):
            result = original_filter(records, band, source_top, source_column_x, settings, *args, **kwargs)
        evidence.filter_result(settings, engine, result[1])
        if len(repaired_counts) == 1:
            evidence.confidence_pool(engine, settings.paddle_rec_score_threshold, repaired_counts[0], result[1])
        else:
            evidence.outcomes["confidence_pool_unresolved:"+engine] += 1
        return result

    def pair_call(paddle_diagnostics, tess_diagnostics, tolerance, min_similarity=.55):
        # Observe actual scoring callbacks, not every possible pair or exact anchor.
        scores = []

        def score_call(*a, **k):
            score = original_pair_score(*a, **k)
            scores.append(float(score))
            return score

        with patch.object(core, "_candidate_pair_score", score_call):
            result = original_pair(paddle_diagnostics, tess_diagnostics, tolerance, min_similarity)
        evidence.pairing_result(tolerance, min_similarity, result, fuzzy_scores=scores)
        return result

    def visual_rescue_call(*args, thresholds_fn, **kwargs):
        reached = False

        def observed_thresholds(settings):
            nonlocal reached
            thresholds = thresholds_fn(settings)
            reached = True
            evidence.visual_gate(thresholds)
            return thresholds

        result = original_visual_rescue(*args, thresholds_fn=observed_thresholds, **kwargs)
        if not reached:
            evidence.outcomes["visual_rescue_skipped_numeric_gate"] += 1
        elif result:
            evidence.outcomes["visual_rescue_numeric_gate_pass"] += 1
        else:
            evidence.outcomes["visual_rescue_numeric_gate_fail"] += 1
        return result

    def layout_call(image, understanding, *, page_index=0, diagnostics=None):
        target = [] if diagnostics is None else diagnostics
        start = len(target)
        result = original_layout(image, understanding, page_index=page_index, diagnostics=target)
        evidence.layout_result(target[start:])
        return result

    def fusion_call(ordinary_entries, ocr_entries, geometry, settings, page_sections=None,
                    review_candidates=None, image=None, *, deps):
        evidence.fusion_call(ordinary_entries, ocr_entries, settings, review_candidates)
        return original_fusion(ordinary_entries, ocr_entries, geometry, settings, page_sections,
                               review_candidates, image, deps=deps)

    with ExitStack() as stack:
        stack.enter_context(patch.object(legacy_separator_search, "find_separator_y", vb_separator_call))
        stack.enter_context(patch.object(legacy_brightness_sampling, "legacy_is_point", vb_support_call))
        stack.enter_context(patch.object(column_band_sampling, "unwrap_column_band_impl", band_call))
        stack.enter_context(patch.object(boundary_measurements, "header_cutoff", header_call))
        stack.enter_context(patch.object(cjk_recovery, "refine_separator_y", valley_call))
        stack.enter_context(patch.object(cjk_recovery, "refine_separator_y_adaptive", adaptive_call))
        stack.enter_context(patch.object(detector_legacy, "_analysis_ink_mask", mask_call))
        stack.enter_context(patch.object(boundary_measurements, "separator_analysis_x_bounds", roi_call))
        stack.enter_context(patch.object(ink_safe_separator, "refine_to_verified_white_gap", gap_call))
        stack.enter_context(patch.object(separator_y, "refine_separator_y", shared_refine_call))
        stack.enter_context(patch.object(auto_layout_policy, "ordinary_page_layout_settings", auto_call))
        stack.enter_context(patch.object(scale_experiment, "detect_at_scale", scale_call))
        stack.enter_context(patch.object(column_tracking_math, "_column_tracking_dimensions", dimension_call))
        stack.enter_context(patch.object(column_path_tracking, "estimate_column_paths", paths_call))
        stack.enter_context(patch.object(analysis_image, "resolve_denoise_strength", denoise_mode_call))
        stack.enter_context(patch.object(analysis_image, "adaptive_speck_remove_mask", denoise_call))
        stack.enter_context(patch.object(core, "_cjk_right_context_metrics", context_call))
        stack.enter_context(patch.object(core, "filter_headword_records", filter_call))
        stack.enter_context(patch.object(core, "_pair_ocr_candidates", pair_call))
        stack.enter_context(patch.object(visual_rescue_policy, "ordinary_strong_edge_visual_rescue", visual_rescue_call))
        stack.enter_context(patch.object(processing, "refined_layout_entry_y_by_line", layout_call))
        stack.enter_context(patch.object(detection_entry_fusion, "fuse_detection_entries", fusion_call))
        yield evidence


def compare_evidence(baseline, variant, field):
    """Compare observed value sets, not event identities or causal effects."""
    def sites(doc):
        result = {}
        for row in doc["fields"][field]:
            key = (row["site"], row["evidence"])
            result.setdefault(key, set()).add(json.dumps(row["value"], sort_keys=True))
        return result

    a, b = sites(baseline), sites(variant)
    shared = a.keys() & b.keys()
    changed = sorted(k[0]+":"+k[1] for k in shared if a[k] != b[k])
    missing = sorted(k[0]+":"+k[1] for k in a.keys()-b.keys())
    added = sorted(k[0]+":"+k[1] for k in b.keys()-a.keys())
    return {"field": field, "common_sites": len(shared), "changed_value_sites": changed,
            "baseline_only_sites": missing, "variant_only_sites": added,
            "status": "observed_values_differ" if changed else
                      "site_coverage_differs" if missing or added else
                      "same_observed_value_sets" if shared else "not_observed"}


def compare_markers(baseline, variant):
    def counts(rows, word):
        return Counter((tuple(row["source_xy"]), row["word"]) if word else tuple(row["source_xy"])
                       for row in rows)
    a, b = counts(baseline, False), counts(variant, False)
    return {"same_coordinate_multiset": a == b,
            "same_coordinate_and_word_multiset": counts(baseline, True) == counts(variant, True),
            "removed_coordinate_occurrences": sum((a-b).values()),
            "added_coordinate_occurrences": sum((b-a).values())}
