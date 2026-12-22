#!/usr/bin/env python3
"""Independent development-only repeatability diagnostic for frozen page inputs.

Reuses the existing isolated child runner; repeats are not new independent
samples and cannot be used as a validation selection report.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import random
from statistics import median
import sys

from run_parameter_sensitivity_study import (
    _expected_jobs, _run_child, _verify_prediction, digest, frozen_bytes,
    manifest, require, strict_json, write_new,
)
from evaluate_page_detection_study import evaluate_page
from study_runtime_evidence import compare_markers

MIN_REPEATS = 2
MAX_REPEATS = 10
ORDER_SEED = 67146


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":"))


def _evidence_signatures(doc):
    # Order of exported rows is not a change. Preserve multiplicity and count
    # rather than comparing only sets of values; outcomes are separate.
    fields = {}
    for field, rows in doc["fields"].items():
        fields[field] = sorted(_encoded(row) for row in rows)
    return fields, _encoded(doc.get("outcomes", {}))


def _timing(values):
    return {"n": len(values), "min_ms": min(values), "median_ms": median(values),
            "max_ms": max(values), "range_ms": max(values)-min(values)}


def summarize_group(rows):
    require(len(rows) >= MIN_REPEATS, "repeat group incomplete")
    rows = sorted(rows, key=lambda item: item["repeat"])
    require([r["repeat"] for r in rows] == list(range(1, len(rows)+1)),
            "repeat identities incomplete")
    first = rows[0]["prediction"]
    for item in rows:
        pred = item["prediction"]
        require(all(_encoded(pred[k]) == _encoded(first[k]) for k in (
            "project", "page", "split", "stratum", "config", "mode", "revision",
            "image_sha256", "source_size", "page_index", "settings_sha256",
            "rules_sha256", "profile_sha256", "detector_input_sha256",
            "study_overrides", "baseline_study_values", "detector_input_study_values",
        )), "repeat inputs differ")
    comparisons = []
    for a, b in combinations(rows, 2):
        pa, pb = a["prediction"], b["prediction"]
        fa, oa = _evidence_signatures(pa["runtime_evidence"])
        fb, ob = _evidence_signatures(pb["runtime_evidence"])
        ma, mb = a["metrics"], b["metrics"]
        comparisons.append({
            "repeats": [a["repeat"], b["repeat"]],
            **compare_markers(pa["markers"], pb["markers"]),
            "changed_runtime_fields": sorted(k for k in fa.keys() | fb.keys()
                                              if fa.get(k) != fb.get(k)),
            "same_runtime_outcomes": oa == ob,
            "delta_counts": {k: mb[k]-ma[k] for k in ("tp", "fp", "fn")},
        })
    return {
        "key": [first["project"], first["page"], first["config"]],
        "stratum": first["stratum"],
        "repeats": len(rows),
        "pairwise_comparisons": comparisons,
        "coordinate_stable": all(r["same_coordinate_multiset"] for r in comparisons),
        "coordinate_word_stable": all(r["same_coordinate_and_word_multiset"] for r in comparisons),
        "runtime_evidence_stable": all(not r["changed_runtime_fields"] and r["same_runtime_outcomes"]
                                       for r in comparisons),
        "count_stable": all(not any(r["delta_counts"].values()) for r in comparisons),
        "count_ranges": {k: [min(r["metrics"][k] for r in rows),
                             max(r["metrics"][k] for r in rows)] for k in ("tp","fp","fn")},
        "timing": _timing([r["prediction"]["timing_ms"] for r in rows]),
    }


def run(plan_path, output_dir, *, repeats, selected=None, runner=None):
    require(type(repeats) is int and MIN_REPEATS <= repeats <= MAX_REPEATS,
            "repeats must be an integer 2..10")
    plan_raw, plan, base = manifest(plan_path)
    runner = runner or _run_child
    require(selected is None or isinstance(selected, (list, tuple)), "invalid configuration selection")
    names = ["baseline"] if selected is None else list(selected)
    require(names and len(set(names)) == len(names) and "baseline" in names,
            "select unique configurations including baseline")
    configs = [c for c in plan["configurations"] if c["name"] in names]
    require(len(configs) == len(names), "unknown configuration")
    jobs = _expected_jobs(plan, base, "development", configs)
    # Interleave every round, rather than running all repeats of one page
    # consecutively. The seed/order are fixed and recorded, not tuned.
    rng = random.Random(ORDER_SEED)
    scheduled = []
    for repeat in range(1, repeats+1):
        round_jobs = list(jobs)
        rng.shuffle(round_jobs)
        scheduled.extend((repeat, page, ref, config) for page, ref, config in round_jobs)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    plan_hash = digest(plan_raw)
    write_new(output / "run-plan.json", {
        "format": "picture-capture-repeatability-plan-v1",
        "manifest_sha256": plan_hash, "split": "development",
        "repeats": repeats, "order_seed": ORDER_SEED,
        "configurations": [c["name"] for c in configs],
        "jobs": [{"repeat": r, "key": [ref["project"],ref["page"],c["name"]]}
                 for r, _, ref, c in scheduled],
    })
    attempts = []
    groups = defaultdict(list)
    for index, (repeat, page, ref, config) in enumerate(scheduled):
        key = [ref["project"], ref["page"], config["name"]]
        item = {"repeat": repeat, "key": key, "status": "failed"}
        try:
            ref_raw = frozen_bytes(base, page["reference"])
            require(strict_json(ref_raw) == ref, "reference changed")
            pred = runner(plan, page, ref, config, base)
            _verify_prediction(pred, plan, page, ref, config)
            metrics = evaluate_page(ref, pred, tolerance_u=plan["tolerance_u"],
                                    tolerance_v=plan["tolerance_v"])
            stem = f"{index:06d}"
            reference_path = output / (stem+"-reference.json")
            prediction_path = output / (stem+"-prediction.json")
            with reference_path.open("xb") as stream:
                stream.write(ref_raw)
            write_new(prediction_path, pred)
            groups[tuple(key)].append({"repeat": repeat, "prediction": pred, "metrics": metrics})
            item.update(status="success", prediction=prediction_path.name,
                        reference=reference_path.name, timing_ms=pred["timing_ms"],
                        detector_input_sha256=pred["detector_input_sha256"])
        except Exception as exc:
            item["error"] = type(exc).__name__ + ": " + str(exc)
        write_new(output / f"{index:06d}-attempt.json", item)
        attempts.append(item)
    failed = sum(a["status"] != "success" for a in attempts)
    report = {
        "format": "picture-capture-repeatability-run-v1", "manifest_sha256": plan_hash,
        "split": "development", "repeats": repeats, "order_seed": ORDER_SEED,
        "attempted": len(attempts), "failed": failed, "attempts": attempts,
        "complete": False, "groups": None, "summary": None,
        "limitations": [
            "Repeats use a fresh child process and temporary OCR cache; machine model caches may persist.",
            "No validation repetitions, parameter selection, confidence intervals or significance tests.",
            "Repeat agreement is not accuracy; accuracy count ranges use the same fixed reference.",
            "Exact coordinates/words are multisets including duplicates, not sequence or marker-ID equality.",
            "Instrumented detector times exclude child startup and copied-input setup; hardware load and cache state vary.",
            "Input hashes and revision declarations do not establish native model binary/environment identity.",
            "No completed summary when any attempt fails or repeated inputs differ.",
        ],
    }
    if not failed:
        try:
            require(len(groups) == len(jobs) and all(len(v) == repeats for v in groups.values()),
                    "repeat ledger incomplete")
            summaries = [summarize_group(rows) for _, rows in sorted(groups.items())]
            report["groups"] = summaries
            report["summary"] = {
                "page_configuration_groups": len(summaries),
                "coordinate_unstable_groups": sum(not r["coordinate_stable"] for r in summaries),
                "coordinate_word_unstable_groups": sum(not r["coordinate_word_stable"] for r in summaries),
                "runtime_evidence_unstable_groups": sum(not r["runtime_evidence_stable"] for r in summaries),
                "accuracy_count_unstable_groups": sum(not r["count_stable"] for r in summaries),
            }
            report["complete"] = True
        except (ValueError, KeyError, TypeError) as exc:
            report["evaluation_error"] = type(exc).__name__ + ": " + str(exc)
    write_new(output / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--repeats", type=int, required=True)
    parser.add_argument("--config", action="append",
                        help="repeat explicitly, including baseline; default baseline only")
    args = parser.parse_args()
    try:
        report = run(args.plan, args.output_dir, repeats=args.repeats, selected=args.config)
        print(json.dumps({"complete": report["complete"], "attempted": report["attempted"],
                          "failed": report["failed"], "report": str(args.output_dir/"report.json")}))
        return 0 if report["complete"] else 1
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
