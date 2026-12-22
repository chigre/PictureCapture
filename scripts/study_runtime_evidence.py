"""Offline, scoped observation of actual detector calls (not a production trace).

Record rounded diagnostic values as reported, and label source-derived limits
as derived. No global logging, persistence, OCR text or per-row identity joins.
Missing sites mean not observed, not proof of a dead setting.
"""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack, contextmanager
import json
from unittest.mock import patch

FIELDS = (
    "paddle_rec_score_threshold", "paddle_min_candidate_score",
    "paddle_boldness_ratio", "paddle_alignment_min_similarity",
    "paddle_alignment_y_tolerance_ratio", "separator_y_max_shift_ratio",
)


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
        self.observe("paddle_rec_score_threshold", engine+":post_merge_confidence",
                     float(settings.paddle_rec_score_threshold), evidence="call_input_with_rows")
        self.observe("paddle_min_candidate_score", engine+":ordinary_score_gate",
                     float(settings.paddle_min_candidate_score), evidence="call_input_with_rows")
        self.observe("paddle_boldness_ratio", engine+":ordinary_bold_cue",
                     float(settings.paddle_boldness_ratio), evidence="call_input_with_rows")
        for row in normal:
            f = row.get("features", {}) or {}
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
                ]}


@contextmanager
def observe_runtime():
    from picture_capture import paddle_headwords_core as core
    from picture_capture import processing
    from picture_capture.quality import detection_entry_fusion
    from picture_capture.ocr import visual_rescue_policy

    evidence = RuntimeEvidence()
    original_filter = core.filter_headword_records
    original_pair = core._pair_ocr_candidates
    original_repair = core._repair_multiline_headword_state_machine
    original_pair_score = core._candidate_pair_score
    original_visual_rescue = visual_rescue_policy.ordinary_strong_edge_visual_rescue
    original_layout = processing.refined_layout_entry_y_by_line
    original_fusion = detection_entry_fusion.fuse_detection_entries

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
