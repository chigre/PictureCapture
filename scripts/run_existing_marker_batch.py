#!/usr/bin/env python3
"""Frozen multi-page development comparison of existing-PDIC refinement.

All pages must use the same declared revision, step cap and named one-factor
overrides. Page-specific effective baseline values remain explicit.
A failed or duplicate page prevents aggregate comparison.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

from evaluate_page_detection_study import digest, nonblank, require, sha256, strict_json, validate_overrides
from run_parameter_sensitivity_study import frozen_bytes
from run_existing_marker_study import FIELDS, run_frozen


def _manifest(raw):
    plan = strict_json(raw)
    require(isinstance(plan, dict) and
            plan.get("format") == "picture-capture-existing-marker-batch-v1" and
            nonblank(plan.get("revision")), "invalid batch plan")
    cap = plan.get("max_steps")
    require(type(cap) is int and 1 <= cap <= 20, "invalid max_steps")
    configs = plan.get("configurations")
    require(isinstance(configs, list) and len(configs) >= 2 and
            all(isinstance(c, dict) and nonblank(c.get("name")) and
                isinstance(c.get("overrides"), dict) for c in configs),
            "invalid configurations")
    names = [c["name"] for c in configs]
    require(len(set(names)) == len(names) and "baseline" in names,
            "unique configurations and baseline required")
    for config in configs:
        overrides = validate_overrides(config["overrides"])
        require(set(overrides) <= FIELDS and
                ((config["name"] == "baseline" and not overrides) or
                 (config["name"] != "baseline" and len(overrides) == 1)),
                "invalid named one-factor configuration")
    pages = plan.get("pages")
    require(isinstance(pages, list) and len(pages) >= 2,
            "at least two declared pages required")
    keys = set()
    for row in pages:
        require(isinstance(row, dict) and
                all(nonblank(row.get(k)) for k in ("project", "page")),
                "invalid declared page")
        key = (row["project"], row["page"])
        require(key not in keys, "duplicate declared page identity")
        keys.add(key)
        spec = row.get("plan")
        require(isinstance(spec, dict) and nonblank(spec.get("path")) and
                sha256(spec.get("sha256")), "page plan path and hash required")
    return plan


def _distance(y, interval):
    return max(interval[0]-y, 0, y-interval[1])


def _page_metrics(trajectory, baseline):
    rows = trajectory["markers"]
    base = baseline["markers"]
    require(bool(rows) and len(rows) == len(base), "unpaired marker counts")
    require(all((a["pdic_index"], a["id"], a["word"], a["initial_source_xy"],
                 a["acceptable_y"]) ==
                (b["pdic_index"], b["id"], b["word"], b["initial_source_xy"],
                 b["acceptable_y"]) for a, b in zip(rows, base)),
            "unpaired marker identity")
    first = trajectory["steps"][0]
    # As in the trajectory owner, a proposed collision is not accepted.
    first_y = ([r["initial_y"] for r in rows] if first["collision_ids"]
               else first["y"])
    first_errors = [_distance(y, r["acceptable_y"]) for y, r in zip(first_y, rows)]
    n = len(rows)
    # Historical reports and fabricated metric-only fixtures lack this evidence.
    controls_present = all(isinstance(r.get("fixed_geometry_controls"), dict)
                           for r in [*rows, *base])
    same_controls = (sum(a["fixed_geometry_controls"] == b["fixed_geometry_controls"]
                         for a, b in zip(rows, base)) if controls_present else None)
    return {
        "markers": n,
        "same_fixed_geometry_controls_markers": same_controls,
        "initial_in_range": sum(r["initial_error_px"] == 0 for r in rows),
        "first_in_range": sum(e == 0 for e in first_errors),
        "final_in_range": sum(r["final_error_px"] == 0 for r in rows),
        "initial_error_sum_px": sum(r["initial_error_px"] for r in rows),
        "first_error_sum_px": sum(first_errors),
        "final_error_sum_px": sum(r["final_error_px"] for r in rows),
        "improved_vs_baseline_final": sum(a["final_error_px"] < b["final_error_px"]
                                         for a, b in zip(rows, base)),
        "worsened_vs_baseline_final": sum(a["final_error_px"] > b["final_error_px"]
                                         for a, b in zip(rows, base)),
        "cumulative_shift_sum_px": sum(r["cumulative_shift_px"] for r in rows),
        "termination": trajectory["termination"],
        "any_inversion": any(step["inversion_ids"] for step in trajectory["steps"]),
    }


def _project_metrics(pages):
    """Weight projects equally, then pages equally within each project."""
    groups = defaultdict(list)
    for page in pages:
        groups[page["project"]].append(page)
    output = []
    for project, members in sorted(groups.items()):
        n = len(members)
        output.append({
            "project": project, "page_count": n,
            "markers": sum(p["markers"] for p in members),
            **{f"page_equal_{stage}_error_px": sum(
                p[f"{stage}_error_sum_px"]/p["markers"] for p in members)/n
               for stage in ("initial", "first", "final")},
            **{f"page_equal_{stage}_in_range_fraction": sum(
                p[f"{stage}_in_range"]/p["markers"] for p in members)/n
               for stage in ("initial", "first", "final")},
        })
    return output


def _aggregate(reports, names):
    result = []
    for name in names:
        pages = []
        for report in reports:
            by_name = {c["name"]: c["trajectory"] for c in report["configurations"]}
            metric = _page_metrics(by_name[name], by_name["baseline"])
            pages.append({"project": report["project"], "page": report["page"], **metric})
        total = sum(p["markers"] for p in pages)
        counts = {k: sum(p[k] for p in pages) for k in (
            "markers", "initial_in_range", "first_in_range", "final_in_range",
            "initial_error_sum_px", "first_error_sum_px", "final_error_sum_px",
            "improved_vs_baseline_final", "worsened_vs_baseline_final",
            "cumulative_shift_sum_px")}
        projects = _project_metrics(pages)
        same = [p["same_fixed_geometry_controls_markers"] for p in pages]
        complete_controls = all(v is not None for v in same)
        result.append({
            "name": name, "page_count": len(pages), **counts,
            "same_fixed_geometry_controls_markers": sum(same) if complete_controls else None,
            "same_fixed_geometry_controls_pages": sum(
                v == p["markers"] for v, p in zip(same, pages)) if complete_controls else None,
            "project_count": len(projects),
            **{f"project_equal_{stage}_error_px": sum(
                p[f"page_equal_{stage}_error_px"] for p in projects)/len(projects)
               for stage in ("initial", "first", "final")},
            **{f"project_equal_{stage}_in_range_fraction": sum(
                p[f"page_equal_{stage}_in_range_fraction"] for p in projects)/len(projects)
               for stage in ("initial", "first", "final")},
            "projects": projects,
            "marker_weighted_final_error_px": counts["final_error_sum_px"]/total,
            "page_equal_final_error_px": sum(p["final_error_sum_px"]/p["markers"]
                                             for p in pages)/len(pages),
            "marker_weighted_first_error_px": counts["first_error_sum_px"]/total,
            "page_equal_first_error_px": sum(p["first_error_sum_px"]/p["markers"]
                                             for p in pages)/len(pages),
            "termination_counts": {k: sum(p["termination"] == k for p in pages)
                                   for k in ("fixed_point", "cycle", "collision", "step_limit")},
            "pages_with_inversion": sum(p["any_inversion"] for p in pages),
            "pages": pages,
        })
    return result


def run(path):
    path = Path(path).resolve()
    return run_frozen_batch(path.read_bytes(), path.parent)


def run_frozen_batch(raw, base, *, split="development", selected=None):
    require((split == "development" and selected is None) or
            (split == "validation" and nonblank(selected) and selected != "baseline"),
            "validation requires selected variant")
    plan = _manifest(raw)
    base = Path(base)
    names = [c["name"] for c in plan["configurations"]
             if split == "development" or c["name"] in ("baseline", selected)]
    require(split == "development" or len(names) == 2, "selected variant absent")
    attempts, reports, images = [], [], set()
    for row in plan["pages"]:
        key = [row["project"], row["page"]]
        try:
            spec = row["plan"]
            child_raw = frozen_bytes(base, spec)
            child = strict_json(child_raw)
            require(isinstance(child, dict) and
                    child.get("revision") == plan["revision"] and
                    type(child.get("max_steps")) is int and
                    child["max_steps"] == plan["max_steps"] and
                    json.dumps(child.get("configurations"), sort_keys=True) ==
                    json.dumps(plan["configurations"], sort_keys=True),
                    "page plan differs from batch contract")
            report = run_frozen(child_raw, (base/spec["path"]).resolve().parent,
                                split=split, selected=selected)
            require([report["project"], report["page"]] == key,
                    "page review identity differs from manifest")
            image = report["input_sha256"]["image"]
            require(image not in images, "duplicate source image bytes")
            images.add(image)
            reports.append(report)
            attempts.append({"key": key, "status": "success", "report": report})
        except Exception as exc:
            # Preserve the denominator and error; never aggregate partial pages.
            attempts.append({"key": key, "status": "failed",
                             "error_type": type(exc).__name__, "error": str(exc)})
    failed = sum(a["status"] == "failed" for a in attempts)
    evaluation, evaluation_error = None, None
    if not failed:
        try:
            evaluation = _aggregate(reports, names)
        except Exception as exc:
            evaluation_error = f"{type(exc).__name__}: {exc}"
    return {
        "format": "picture-capture-existing-marker-batch-report-v1",
        "manifest_sha256": digest(raw), "revision": plan["revision"], "split": split,
        "max_steps": plan["max_steps"], "attempted": len(attempts), "failed": failed,
        "complete": failed == 0 and evaluation is not None, "attempts": attempts,
        "evaluation": evaluation, "evaluation_error": evaluation_error,
        "limitations": [
            "Descriptive comparison only; no automatic configuration selection.",
            "Declared revision, not a verified repository checkout; exact image-byte deduplication only.",
            "Fixed canonical geometry and leaf trajectories, not full production refinement or save.",
            "Project, page and marker weighted descriptive metrics; not statistical inference.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = run(args.plan)
        payload = json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(payload + "\n")
        return 0 if report["complete"] else 1
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
