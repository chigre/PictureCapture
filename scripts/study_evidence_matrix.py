"""Conservative per-field evidence matrix for complete paired sensitivity runs.

Never infer dead settings, optimal values, or causal effects from equality.
Counts are page/config comparisons, not independent samples or unique words.
"""
from collections import Counter
import json

from study_parameter_schema import STUDY_RANGES
from study_runtime_evidence import compare_markers

TIERS = ("context", "derived", "observed")
STATUSES = ("not_observed", "coverage_differs", "values_differ", "same_values")


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _components(row):
    """Separate control metadata from actual effective returns.

    Conservative default: unknown evidence kinds/sites are context only.
    Reported rounded diagnostics and unexecuted formulae are derived.
    """
    site, kind, value = row["site"], row["evidence"], row["value"]
    if site == "ordinary_auto:field_result" and kind == "observed_return":
        yield "context", "selection", {k: value[k] for k in ("selected", "master", "applied")}
        yield "observed", "returned_value", value["value"]
    elif site == "layout_scale:returned_field" and kind == "observed_return":
        yield "context", "selection", value["selected"]
        yield "observed", "returned_value", value["value"]
    elif site == "cjk_context:sampled_width" and kind == "observed_return":
        yield "derived", "resolved_percent", value["effective_percent"]
        yield "observed", "sampled_pixels", value["width_px"]
    elif site == "denoise:actual_profile" and kind == "observed_return":
        yield "context", "requested", value["requested"]
        yield "observed", "numeric_profile", {k:v for k,v in value.items() if k != "requested"}
    elif site in {"denoise:resolved_mode", "cjk_context:enabled"}:
        yield "context", "resolved_control", value
    elif kind in {"observed_return", "observed_repair_pool_and_filter_result",
                  "observed_threshold_resolver_result", "reported"}:
        # 'reported' currently denotes the actual Layout adapter max_move
        # diagnostic. Other reported values are not assumed to be reached.
        if kind == "reported" and site != "layout_adapter:max_move_px":
            yield "context", "unclassified_report", value
        else:
            yield "observed", "value", value
    elif kind in {"derived_from_call", "derived_from_observed_scored_edges", "reported_rounded"}:
        yield "derived", "value", value
    else:
        yield "context", "value", value


def _sites(prediction, field):
    tiers = {tier: {} for tier in TIERS}
    for row in prediction["runtime_evidence"]["fields"][field]:
        for tier, component, value in _components(row):
            key = (row["site"], row["evidence"], component)
            counter = tiers[tier].setdefault(key, Counter())
            counter[_canonical(value)] += row["count"]
    return tiers


def _tier_compare(a, b):
    common = a.keys() & b.keys()
    changed = sorted(":".join(k) for k in common if a[k].keys() != b[k].keys())
    frequency = sorted(":".join(k) for k in common if a[k] != b[k])
    removed = sorted(":".join(k) for k in a.keys()-b.keys())
    added = sorted(":".join(k) for k in b.keys()-a.keys())
    return {
        "status": "values_differ" if changed else
                  "coverage_differs" if added or removed else
                  "same_values" if common else "not_observed",
        "changed_value_sites": changed, "changed_count_or_value_sites": frequency,
        "baseline_only_sites": removed, "variant_only_sites": added,
        "common_sites": len(common),
        "baseline_visits": sum(sum(c.values()) for c in a.values()),
        "variant_visits": sum(sum(c.values()) for c in b.values()),
    }


def compare_page(baseline, variant, field):
    a, b = _sites(baseline, field), _sites(variant, field)
    tiers = {tier: _tier_compare(a[tier], b[tier]) for tier in TIERS}
    markers = compare_markers(baseline["markers"], variant["markers"])
    before = baseline["detector_input_study_values"][field]
    after = variant["detector_input_study_values"][field]
    # Numeric 1 and 1.0 are equivalent inputs; bool/enum are not numeric.
    unchanged = type(before) is type(after) and before == after or (
        type(before) in (int,float) and type(after) in (int,float) and before == after)
    observed = tiers["observed"]
    if unchanged:
        status = "entry_unchanged"
    elif observed["changed_value_sites"]:
        status = "observed_values_differ"
    elif observed["baseline_only_sites"] or observed["variant_only_sites"]:
        status = "observed_coverage_differs"
    elif observed["common_sites"]:
        status = "same_observed_values"
    elif tiers["derived"]["status"] != "not_observed":
        status = "derived_only"
    elif tiers["context"]["status"] != "not_observed":
        status = "context_only"
    else:
        status = "not_observed"
    return {"field": field, "entry_before": before, "entry_after": after,
            "entry_unchanged": unchanged, "status": status, "tiers": tiers, **markers}


def build_matrix(observations, evaluation):
    """Input is the verified, complete run, keyed by (project,page,config)."""
    metrics = {(p["project"], p["page"], p["config"]): p for p in evaluation["pages"]}
    if set(metrics) != set(observations):
        raise ValueError("matrix requires identical evaluated and observed page/config keys")
    baselines = {key[:2]: value for key,value in observations.items() if key[2] == "baseline"}
    if not baselines:
        raise ValueError("missing baseline pages")
    rows = []
    for key, pred in sorted(observations.items()):
        if key[2] == "baseline":
            continue
        if key[:2] not in baselines:
            raise ValueError("missing paired baseline")
        if len(pred["study_overrides"]) != 1:
            raise ValueError("matrix requires one-factor variants")
        field = next(iter(pred["study_overrides"]))
        base = baselines[key[:2]]
        bp, vp = metrics[(*key[:2], "baseline")], metrics[key]
        rows.append({"key": list(key), "split": pred["split"], "stratum": pred["stratum"],
                     **compare_page(base, pred, field),
                     "delta_counts": {k:vp[k]-bp[k] for k in ("tp","fp","fn")}})
    output = []
    for field in STUDY_RANGES:
        group = [row for row in rows if row["field"] == field]
        baseline_coverage = Counter()
        for pred in baselines.values():
            tiers = _sites(pred, field)
            for tier in TIERS:
                baseline_coverage[tier] += bool(tiers[tier])
        variants = []
        for name in sorted({row["key"][2] for row in group}):
            cases = [row for row in group if row["key"][2] == name]
            variants.append({"config": name, "pages": len(cases),
                             "projects": len({row["key"][0] for row in cases}),
                             "status_counts": dict(Counter(row["status"] for row in cases)),
                             "coordinate_changed_pages": sum(not row["same_coordinate_multiset"] for row in cases),
                             "word_or_coordinate_changed_pages": sum(not row["same_coordinate_and_word_multiset"] for row in cases),
                             "unchanged_entry_changed_output_pages": sum(row["entry_unchanged"] and
                                  not row["same_coordinate_and_word_multiset"] for row in cases),
                             "delta_counts": {k:sum(row["delta_counts"][k] for row in cases)
                                              for k in ("tp","fp","fn")}})
        output.append({"field": field, "baseline_pages": len(baselines),
                       "baseline_coverage": dict(baseline_coverage),
                       "study_status": "compared" if group else "not_varied",
                       "comparisons": len(group), "variants": variants})
    return {"format": "picture-capture-parameter-evidence-matrix-v1",
            "fields": output, "page_comparisons": rows,
            "limitations": [
                "Observed values are scoped call/return or reached-gate evidence, not exhaustive execution.",
                "Context changes alone do not establish effective value changes. Derived formulas are not observations.",
                "Equal sets do not establish saturation or equivalence outside these pages; count changes remain separate.",
                "No-op overrides with changed output are a reproducibility warning, not a parameter effect.",
                "Counts are paired page/config comparisons; no causal, statistical, or optimal-range inference.",
            ]}
