#!/usr/bin/env python3
"""Bind project-disjoint development and validation plans to a manual freeze.

The manifest must commit both sets of batch-plan bytes. Validation evaluates
only baseline and a manually selected variant. Hashes are integrity checks,
not signatures or proof of prospective registration.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from evaluate_page_detection_study import digest, nonblank, require, sha256, strict_json
from run_parameter_sensitivity_study import frozen_bytes
from run_existing_marker_batch import _manifest, _aggregate, run_frozen_batch


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False)


def _load_design(path):
    path = Path(path).resolve()
    raw = path.read_bytes()
    design = strict_json(raw)
    require(isinstance(design, dict) and
            design.get("format") == "picture-capture-existing-marker-design-v1",
            "invalid split design")
    batches, projects, images = {}, {}, {}
    for split in ("development", "validation"):
        spec = design.get(split)
        batch_raw = frozen_bytes(path.parent, spec)
        base = (path.parent/spec["path"]).resolve().parent
        plan = _manifest(batch_raw)
        rows = []
        projects[split], images[split] = set(), set()
        for page in plan["pages"]:
            child_spec = page["plan"]
            child = strict_json(frozen_bytes(base, child_spec))
            require(isinstance(child, dict) and
                    child.get("format") == "picture-capture-existing-marker-plan-v1" and
                    child.get("revision") == plan["revision"] and
                    type(child.get("max_steps")) is int and
                    child["max_steps"] == plan["max_steps"] and
                    _canonical(child.get("configurations")) == _canonical(plan["configurations"]),
                    "child plan differs from split contract")
            hashes = {}
            for field in ("image", "pdic", "reference", "effective_settings"):
                item = child.get(field)
                require(isinstance(item, dict) and nonblank(item.get("path")) and
                        sha256(item.get("sha256")), "invalid child input spec")
                hashes[field] = item["sha256"]
            require(hashes["image"] not in images[split], "duplicate declared image bytes")
            images[split].add(hashes["image"])
            projects[split].add(page["project"])
            rows.append((page, hashes))
        batches[split] = (batch_raw, base, plan, rows)
    a, v = batches["development"][2], batches["validation"][2]
    require(all(_canonical(a[k]) == _canonical(v[k])
                for k in ("revision", "max_steps", "configurations")),
            "split contracts differ")
    require(projects["development"].isdisjoint(projects["validation"]),
            "project leakage across splits")
    require(images["development"].isdisjoint(images["validation"]),
            "image leakage across splits")
    return raw, batches


def development(design_path):
    raw, batches = _load_design(design_path)
    batch_raw, base, _, _ = batches["development"]
    report = run_frozen_batch(batch_raw, base)
    return {**report, "design_sha256": digest(raw)}


def _check_development(raw, design_raw, batch):
    report = strict_json(raw)
    batch_raw, _, plan, rows = batch
    require(isinstance(report, dict) and
            report.get("format") == "picture-capture-existing-marker-batch-report-v1" and
            report.get("split") == "development" and report.get("complete") is True and
            report.get("design_sha256") == digest(design_raw) and
            report.get("manifest_sha256") == digest(batch_raw) and
            report.get("revision") == plan["revision"] and
            report.get("max_steps") == plan["max_steps"] and
            report.get("attempted") == len(rows) and report.get("failed") == 0 and
            report.get("evaluation_error") is None, "complete exact-design development required")
    attempts = report.get("attempts")
    require(isinstance(attempts, list) and len(attempts) == len(rows),
            "incomplete development ledger")
    reports = []
    names = [c["name"] for c in plan["configurations"]]
    for attempt, (page, hashes) in zip(attempts, rows):
        key = [page["project"], page["page"]]
        require(isinstance(attempt, dict) and attempt.get("key") == key and
                attempt.get("status") == "success", "invalid development attempt")
        child = attempt.get("report")
        require(isinstance(child, dict) and child.get("split") == "development" and
                [child.get("project"), child.get("page")] == key and
                child.get("plan_sha256") == page["plan"]["sha256"] and
                child.get("input_sha256") == hashes and
                child.get("revision") == plan["revision"] and
                child.get("max_steps") == plan["max_steps"] and
                isinstance(child.get("configurations"), list) and
                [c.get("name") for c in child["configurations"]] == names,
                "development report identity mismatch")
        reports.append(child)
    require(_canonical(report.get("evaluation")) == _canonical(_aggregate(reports, names)),
            "development aggregate inconsistent with ledger")
    return names


def _freeze_value(design_raw, batches, report_raw, selected, reviewer):
    names = _check_development(report_raw, design_raw, batches["development"])
    require(nonblank(reviewer) and selected != "baseline" and selected in names,
            "explicit nonbaseline selection and reviewer required")
    return {"format": "picture-capture-existing-marker-freeze-v1",
            "design_sha256": digest(design_raw),
            "development_report_sha256": digest(report_raw),
            "validation_manifest_sha256": digest(batches["validation"][0]),
            "selected": selected, "reviewer": reviewer}


def freeze(design_path, report_path, selected, reviewer):
    design_raw, batches = _load_design(design_path)
    return _freeze_value(design_raw, batches, Path(report_path).read_bytes(),
                         selected, reviewer)


def validation(design_path, report_path, freeze_path):
    design_raw, batches = _load_design(design_path)
    report_raw = Path(report_path).read_bytes()
    freeze_raw = Path(freeze_path).read_bytes()
    choice = strict_json(freeze_raw)
    require(isinstance(choice, dict), "invalid freeze")
    expected = _freeze_value(design_raw, batches, report_raw, choice.get("selected"),
                             choice.get("reviewer"))
    require(choice == expected, "freeze differs from exact design or report")
    raw, base, _, _ = batches["validation"]
    report = run_frozen_batch(raw, base, split="validation", selected=choice["selected"])
    return {**report, "design_sha256": digest(design_raw),
            "development_report_sha256": digest(report_raw),
            "freeze_sha256": digest(freeze_raw), "selected": choice["selected"],
            "selection_reviewer": choice["reviewer"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", type=Path)
    parser.add_argument("action", choices=("development", "freeze", "validation"))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--freeze", type=Path)
    parser.add_argument("--selected")
    parser.add_argument("--reviewer")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "development":
            result = development(args.design)
        elif args.action == "freeze":
            require(args.report is not None, "development report required")
            result = freeze(args.design, args.report, args.selected, args.reviewer)
        else:
            require(args.report is not None and args.freeze is not None,
                    "development report and freeze required")
            result = validation(args.design, args.report, args.freeze)
        payload = json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(payload + "\n")
        return 0 if result.get("complete", True) else 1
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
