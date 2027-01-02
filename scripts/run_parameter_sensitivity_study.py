#!/usr/bin/env python3
"""Run a frozen, local, one-factor-at-a-time page sensitivity study.

Each attempt uses an isolated child process and temporary inputs. A failure
never becomes an empty prediction or disappears from the denominator.
No automatic parameter selection; validation requires an explicit freeze.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from evaluate_page_detection_study import (
    MODES, STUDY_RANGES, digest, evaluate, image_identity, nonblank, require,
    sha256, strict_json, validate_overrides, validate_prediction, validate_reference,
)

from study_runtime_evidence import compare_evidence, compare_markers
from study_parameter_schema import OCR_ONLY_FIELDS

SCRIPT = Path(__file__).with_name("evaluate_page_detection_study.py")


def read_json(path):
    raw = Path(path).read_bytes()
    return raw, strict_json(raw)


def frozen_bytes(base, spec):
    require(isinstance(spec, dict) and nonblank(spec.get("path"))
            and sha256(spec.get("sha256")), "input requires path and SHA-256")
    path = (base / spec["path"]).resolve()
    raw = path.read_bytes()
    require(digest(raw) == spec["sha256"], "input changed: " + str(path))
    return raw


def manifest(path):
    path = Path(path).resolve()
    raw, value = read_json(path)
    require(isinstance(value, dict) and value.get("format") == "picture-capture-sensitivity-plan-v1",
            "invalid study plan")
    require(value.get("mode") in MODES and nonblank(value.get("revision")), "mode/revision required")
    require(all(type(value.get(k)) is int and value[k] >= 0
                for k in ("tolerance_u", "tolerance_v")), "predeclare integer tolerances")
    timeout = value.get("timeout_seconds")
    require(type(timeout) is int and 1 <= timeout <= 3600, "timeout must be 1..3600 seconds")
    configs = value.get("configurations")
    require(isinstance(configs, list) and len(configs) >= 2, "baseline and variants required")
    names, signatures = set(), set()
    for item in configs:
        require(isinstance(item, dict) and nonblank(item.get("name")), "invalid configuration")
        name = item["name"]
        require(name not in names, "duplicate configuration name")
        names.add(name)
        overrides = validate_overrides(item.get("overrides"))
        require((name == "baseline" and not overrides) or
                (name != "baseline" and len(overrides) == 1), "one-factor variants only")
        signature = tuple(sorted(overrides.items()))
        require(signature not in signatures, "duplicate parameter vector")
        signatures.add(signature)
    require("baseline" in names, "baseline required")
    if value["mode"] == "left_edge":
        require(all(key not in OCR_ONLY_FIELDS for item in configs for key in item["overrides"]),
                "OCR parameter sweep requires OCR or combined mode")
    pages = value.get("pages")
    require(isinstance(pages, list) and pages, "pages required")
    refs, splits, images = set(), {}, set()
    for item in pages:
        require(isinstance(item, dict) and type(item.get("page_index")) is int
                and item["page_index"] >= 0, "page index required")
        ref_raw = frozen_bytes(path.parent, item.get("reference"))
        identity, _, _ = validate_reference(strict_json(ref_raw))
        project, page, split, _, image_hash, _ = identity
        key = (project, page)
        require(key not in refs and image_hash not in images, "duplicate page/image")
        refs.add(key)
        images.add(image_hash)
        require(splits.setdefault(project, split) == split, "project leakage")
        require(item.get("image", {}).get("sha256") == image_hash,
                "image hash differs from manual reference")
        for name in ("image", "settings", "rules", "profile"):
            if name in ("image", "settings") or item.get(name) is not None:
                frozen_bytes(path.parent, item.get(name))
        require(not item.get("profile") or item.get("rules"), "Profile requires rules")
    require(set(splits.values()) == {"development", "validation"}, "both project-disjoint splits required")
    return raw, value, path.parent


def write_new(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=True, indent=2, allow_nan=False)


def _expected_jobs(plan, base, split, configs):
    jobs = []
    for page in plan["pages"]:
        reference = strict_json(frozen_bytes(base, page["reference"]))
        if reference["split"] != split:
            continue
        for config in configs:
            jobs.append((page, reference, config))
    require(bool(jobs), "no jobs for split")
    return jobs


def _job_key(ref, config):
    return [ref["project"], ref["page"], config["name"]]


def _complete_development(report, plan_hash, jobs):
    require(isinstance(report, dict) and report.get("format") == "picture-capture-sensitivity-run-v1"
            and report.get("manifest_sha256") == plan_hash
            and report.get("split") == "development" and report.get("complete") is True,
            "complete development report for exact plan required")
    attempts = report.get("attempts")
    require(isinstance(attempts, list) and all(a.get("status") == "success" for a in attempts)
            and [a.get("key") for a in attempts] == [_job_key(ref, c) for _, ref, c in jobs],
            "development attempt ledger incomplete")
    require(isinstance(report.get("evaluation"), dict), "development evaluation missing")


def freeze(plan_path, report_path, selected, reviewer):
    plan_raw, plan, base = manifest(plan_path)
    report_raw, report = read_json(report_path)
    jobs = _expected_jobs(plan, base, "development", plan["configurations"])
    _complete_development(report, digest(plan_raw), jobs)
    require(nonblank(reviewer) and selected != "baseline" and
            any(c["name"] == selected for c in plan["configurations"]),
            "explicit nonbaseline selection and reviewer required")
    return {"format": "picture-capture-sensitivity-freeze-v1",
            "manifest_sha256": digest(plan_raw), "development_report_sha256": digest(report_raw),
            "selected": selected, "reviewer": reviewer}


def _run_child(plan, page, reference, config, base):
    with tempfile.TemporaryDirectory(prefix="picture-capture-sensitivity-input-") as temp:
        root = Path(temp)
        files = {}
        for key in ("image", "settings", "rules", "profile"):
            if page.get(key) is not None:
                target = root / (key + (".json" if key in ("settings", "profile") else ".bin"))
                target.write_bytes(frozen_bytes(base, page[key]))
                files[key] = target
        _, image = image_identity(files["image"])
        require(image["image_sha256"] == reference["image_sha256"] and
                image["source_size"] == reference["source_size"], "reference/image mismatch")
        command = [sys.executable, str(SCRIPT), "capture",
                   "--image", str(files["image"]), "--settings", str(files["settings"]),
                   "--mode", plan["mode"], "--revision", plan["revision"],
                   "--config", config["name"], "--page-index", str(page["page_index"]),
                   "--overrides-json", json.dumps(config["overrides"], allow_nan=False)]
        for key in ("project", "page", "stratum", "split"):
            command.extend(["--"+key, reference[key]])
        for key in ("rules", "profile"):
            if key in files:
                command.extend(["--"+key, str(files[key])])
        result = subprocess.run(command, capture_output=True, timeout=plan["timeout_seconds"])
        require(result.returncode == 0, "detector subprocess failed: " +
                result.stderr.decode("utf-8", errors="replace")[-2000:])
        return strict_json(result.stdout)


def _verify_prediction(prediction, plan, page, ref, config):
    identity, _ = validate_prediction(prediction)
    require(identity == validate_reference(ref)[0], "prediction/reference identity mismatch")
    require(prediction["config"] == config["name"] and prediction["mode"] == plan["mode"]
            and prediction["revision"] == plan["revision"]
            and prediction["page_index"] == page["page_index"], "prediction run identity mismatch")
    for key in ("settings", "rules", "profile"):
        expected = page[key]["sha256"] if page.get(key) else None
        require(prediction.get(key+"_sha256") == expected, "prediction input digest mismatch: " + key)
    require(sha256(prediction.get("detector_input_sha256")) and
            prediction.get("study_overrides") == config["overrides"], "unverified detector input")
    initial, applied = prediction.get("baseline_study_values"), prediction.get("detector_input_study_values")
    require(isinstance(initial, dict) and isinstance(applied, dict) and
            set(initial) == set(applied) == set(STUDY_RANGES), "incomplete parameter evidence")
    def equivalent(a, b):
        # bool is a subclass of int: JSON 1 must not witness true.
        return (type(a) is type(b) and a == b) or (
            type(a) in (int, float) and type(b) in (int, float) and a == b)
    require(all(equivalent(applied[key], config["overrides"].get(key, initial[key])) for key in STUDY_RANGES),
            "parameter did not reach detector input")
    evidence = prediction.get("runtime_evidence")
    require(isinstance(evidence, dict) and evidence.get("format") == "picture-capture-runtime-evidence-v1"
            and isinstance(evidence.get("fields"), dict) and set(evidence["fields"]) == set(STUDY_RANGES)
            and all(isinstance(rows, list) and all(isinstance(row, dict) and
                    nonblank(row.get("site")) and nonblank(row.get("evidence")) and "value" in row and
                    type(row.get("count")) is int and row["count"] > 0 for row in rows)
                    for rows in evidence["fields"].values()), "missing runtime observation evidence")
    outcomes = evidence.get("outcomes")
    require(isinstance(outcomes, dict) and all(nonblank(key) and type(count) is int
            and count >= 0 for key, count in outcomes.items()),
            "missing or invalid runtime outcome evidence")
    return [key for key, val in config["overrides"].items() if equivalent(initial[key], val)]


def run(plan_path, split, output_dir, *, freeze_path=None, report_path=None, runner=None):
    runner = runner or _run_child
    plan_raw, plan, base = manifest(plan_path)
    require(split in ("development", "validation"), "invalid study split")
    plan_hash = digest(plan_raw)
    configs = plan["configurations"]
    frozen_selection = None
    if split == "validation":
        require(freeze_path is not None and report_path is not None, "validation requires freeze and development report")
        _, selection = read_json(freeze_path)
        require(isinstance(selection, dict) and selection.get("format") == "picture-capture-sensitivity-freeze-v1",
                "invalid freeze document")
        expected = freeze(plan_path, report_path, selection.get("selected"), selection.get("reviewer"))
        require(selection == expected, "freeze does not match exact plan/development report")
        frozen_selection = selection
        configs = [c for c in configs if c["name"] in ("baseline", selection["selected"])]
    else:
        require(freeze_path is None and report_path is None, "development does not use freeze")
    jobs = _expected_jobs(plan, base, split, configs)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    write_new(output / "run-plan.json", {"manifest_sha256": plan_hash, "split": split,
                "jobs": [_job_key(ref, c) for _, ref, c in jobs], "freeze": frozen_selection})
    attempts, pairs = [], []
    baseline_snapshots = {}
    observations = {}
    for index, (page, ref, config) in enumerate(jobs):
        key = _job_key(ref, config)
        item = {"key": key, "status": "failed"}
        try:
            # Freeze reference bytes again for this attempt and its evaluation.
            ref_raw = frozen_bytes(base, page["reference"])
            require(strict_json(ref_raw) == ref, "reference changed")
            prediction = runner(plan, page, ref, config, base)
            unchanged = _verify_prediction(prediction, plan, page, ref, config)
            initial = prediction["baseline_study_values"]
            page_key = tuple(key[:2])
            require(baseline_snapshots.setdefault(page_key, initial) == initial,
                    "loaded baseline parameter values changed between configurations")
            stem = f"{index:06d}"
            rpath, ppath = output / (stem+"-reference.json"), output / (stem+"-prediction.json")
            with rpath.open("xb") as stream:
                stream.write(ref_raw)
            write_new(ppath, prediction)
            pairs.append((rpath, ppath))
            observations[tuple(key)] = prediction
            item.update(status="success", prediction=ppath.name, reference=rpath.name,
                        detector_input_sha256=prediction["detector_input_sha256"],
                        unchanged_overrides=unchanged, timing_ms=prediction["timing_ms"])
        except Exception as exc:
            item["error"] = type(exc).__name__ + ": " + str(exc)
        write_new(output / f"{index:06d}-attempt.json", item)
        attempts.append(item)
    complete = all(a["status"] == "success" for a in attempts)
    report = {"format": "picture-capture-sensitivity-run-v1", "manifest_sha256": plan_hash,
              "split": split, "complete": complete, "freeze": frozen_selection,
              "attempts": attempts, "evaluation": None,
              "attempted": len(attempts), "failed": sum(a["status"] != "success" for a in attempts)}
    if complete:
        try:
            evaluation = evaluate(pairs, tolerance_u=plan["tolerance_u"],
                                  tolerance_v=plan["tolerance_v"])
            comparisons = []
            for (project, page_id, name), variant in observations.items():
                if name == "baseline":
                    continue
                baseline = observations[(project, page_id, "baseline")]
                field = next(iter(variant["study_overrides"]))
                comparisons.append({"key": [project, page_id, name],
                    **compare_evidence(baseline["runtime_evidence"], variant["runtime_evidence"], field),
                    **compare_markers(baseline["markers"], variant["markers"])})
            from study_evidence_matrix import build_matrix
            matrix = build_matrix(observations, evaluation)
            from study_paired_project_effects import summarize
            effects = summarize(evaluation)
            # An unchanged full detector input hash is a stronger witness
            # than equality of the one overridden setting alone.
            reproducibility = []
            for key, pred in observations.items():
                if key[2] == "baseline":
                    continue
                base = observations[(*key[:2], "baseline")]
                if pred["detector_input_sha256"] == base["detector_input_sha256"]:
                    comparison = compare_markers(base["markers"], pred["markers"])
                    reproducibility.append({"key": list(key), **comparison})
            report["evaluation"] = evaluation
            report["paired_project_effects"] = effects
            report["identical_input_comparisons"] = reproducibility
            report["runtime_comparisons"] = comparisons
            report["parameter_evidence_matrix"] = matrix
        except Exception as exc:
            report["complete"] = False
            report["evaluation"] = None
            report["evaluation_error"] = type(exc).__name__ + ": " + str(exc)
    write_new(output / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("freeze")
    p.add_argument("plan", type=Path)
    p.add_argument("report", type=Path)
    p.add_argument("--selected", required=True)
    p.add_argument("--reviewer", required=True)
    p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("run")
    p.add_argument("plan", type=Path)
    p.add_argument("--split", choices=("development", "validation"), required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--freeze", type=Path)
    p.add_argument("--development-report", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "freeze":
            write_new(args.output, freeze(args.plan, args.report, args.selected, args.reviewer))
            return 0
        result = run(args.plan, args.split, args.output_dir, freeze_path=args.freeze,
                     report_path=args.development_report)
        print(json.dumps({"complete": result["complete"], "attempted": result["attempted"],
                          "failed": result["failed"], "report": str(args.output_dir / "report.json")}))
        return 0 if result["complete"] else 1
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
