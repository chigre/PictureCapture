#!/usr/bin/env python3
"""Run a frozen, single-page existing-PDIC refinement sensitivity diagnostic.

Fixed declared geometry; source pixels and exact captured PDIC bytes are
bound to an independently reviewed reference. Never saves project artifacts.
"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageOps

from evaluate_page_detection_study import digest, nonblank, require, strict_json, validate_overrides
from run_parameter_sensitivity_study import frozen_bytes
from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.io.formats import parse_pdic_bytes
from picture_capture.refinement.parameter_effects import manual_effective_controls
from study_existing_marker_trajectory import _validated_rows, evaluate_trajectory

FIELDS = frozenset({
    "separator_y_max_shift_ratio", "paddle_separator_search_ratio",
    "paddle_separator_safety_px", "paddle_separator_roi_width_ratio",
    "paddle_separator_column_margin", "paddle_separator_band_radius",
})


def _settings_and_configs(raw, configs):
    initial = validate_overrides(strict_json(raw))
    require(set(initial) == FIELDS, "exact six effective refinement settings required")
    require(isinstance(configs, list) and len(configs) >= 2,
            "baseline and at least one variant required")
    names, vectors, output = set(), set(), []
    for config in configs:
        require(isinstance(config, dict) and nonblank(config.get("name")),
                "invalid configuration")
        name = config["name"]
        require(name not in names, "duplicate configuration name")
        names.add(name)
        overrides = validate_overrides(config.get("overrides"))
        require(set(overrides) <= FIELDS, "not an existing-marker leaf parameter")
        require((name == "baseline" and not overrides) or
                (name != "baseline" and len(overrides) == 1),
                "one-factor variants only")
        require(all(initial[key] != value for key, value in overrides.items()),
                "variant must differ from baseline")
        effective = {**initial, **overrides}
        signature = tuple(sorted(effective.items()))
        require(signature not in vectors, "duplicate effective configuration")
        vectors.add(signature)
        output.append((name, effective))
    require("baseline" in names, "baseline required")
    return output


def _bind_reference(raw, *, image_sha, pdic_sha, entries, size, transform, split="development"):
    doc = strict_json(raw)
    require(isinstance(doc, dict) and
            doc.get("format") == "picture-capture-existing-marker-reference-v1",
            "invalid existing-marker reference")
    require(doc.get("split") == split and
            doc.get("label_source") == "independent_manual_review" and
            doc.get("complete_page_reviewed") is True and
            all(nonblank(doc.get(k)) for k in ("project", "page", "reviewer")),
            "complete declared independent split review required")
    require(doc.get("image_sha256") == image_sha and doc.get("pdic_sha256") == pdic_sha,
            "reference does not bind exact image and PDIC bytes")
    declared_size = doc.get("source_size")
    require(isinstance(declared_size, list) and len(declared_size) == 2 and
            all(type(v) is int for v in declared_size) and tuple(declared_size) == size
            and doc.get("transform") == transform.kind, "reference geometry mismatch")
    reviewed = doc.get("markers")
    require(isinstance(reviewed, list) and len(reviewed) == len(entries) and bool(entries),
            "review must cover every original PDIC row")
    rows = []
    for index, (entry, row) in enumerate(zip(entries, reviewed)):
        require(isinstance(row, dict) and type(row.get("pdic_index")) is int
                and row["pdic_index"] == index, "reference row order mismatch")
        xy = row.get("source_xy")
        require(isinstance(xy, list) and len(xy) == 2 and
                all(type(v) is int and 0 <= v < limit for v, limit in zip(xy, size))
                and xy == [entry.x, entry.y] and row.get("word") == entry.word,
                "reference PDIC identity mismatch")
        x, y = transform.source_to_canonical_point(*xy, size)
        # Canonical positions always derive from the actual saved source XY.
        rows.append({**row, "x": x, "y": y, "word": entry.word})
    return doc, rows


def run(plan_path):
    path = Path(plan_path).resolve()
    return run_frozen(path.read_bytes(), path.parent)


def prepare_frozen(raw, base, *, split="development"):
    """Validate frozen inputs and reviewed geometry without running refinement."""
    require(split in ("development", "validation"), "invalid split")
    plan = strict_json(raw)
    require(isinstance(plan, dict) and
            plan.get("format") == "picture-capture-existing-marker-plan-v1" and
            nonblank(plan.get("revision")), "invalid refinement plan")
    require(type(plan.get("max_steps")) is int and 1 <= plan["max_steps"] <= 20,
            "max_steps must be integer 1..20")
    transform = LayoutTransform(plan.get("transform"))
    inputs = {key: frozen_bytes(Path(base), plan.get(key))
              for key in ("image", "pdic", "reference", "effective_settings")}
    hashes = {key: digest(value) for key, value in inputs.items()}
    configs = _settings_and_configs(inputs["effective_settings"], plan.get("configurations"))
    entries = parse_pdic_bytes(Path(plan["pdic"]["path"]), inputs["pdic"])
    with Image.open(io.BytesIO(inputs["image"])) as source:
        require(getattr(source, "n_frames", 1) == 1, "single image frame required")
        size = source.size
        with transform.canonical_image_for_analysis(source) as canonical:
            with ImageOps.grayscale(canonical) as plane:
                gray = np.array(plane, dtype=np.uint8, copy=True)
    doc, rows = _bind_reference(inputs["reference"], image_sha=hashes["image"],
                                pdic_sha=hashes["pdic"], entries=entries,
                                size=size, transform=transform, split=split)
    _validated_rows(gray, rows)
    gray.setflags(write=False)
    return plan, hashes, configs, transform, size, gray, doc, rows


def run_frozen(raw, base, *, split="development", selected=None):
    """Evaluate captured plan bytes relative to their original directory."""
    require((split == "development" and selected is None) or
            (split == "validation" and nonblank(selected) and selected != "baseline"),
            "validation requires selected variant")
    plan, hashes, configs, transform, size, gray, doc, rows = prepare_frozen(
        raw, base, split=split)
    if split == "validation":
        configs = [(name, effective) for name, effective in configs
                   if name in ("baseline", selected)]
        require(len(configs) == 2, "selected variant absent")
    baseline_settings = SimpleNamespace(**dict(configs)["baseline"])
    baseline_controls = [manual_effective_controls(row, baseline_settings) for row in rows]
    results = []
    for name, effective in configs:
        settings = SimpleNamespace(**effective)
        report = evaluate_trajectory(gray, rows, settings,
                                     max_steps=plan["max_steps"])
        for row, result, baseline_control in zip(rows, report["markers"], baseline_controls):
            controls = manual_effective_controls(row, settings)
            result["fixed_geometry_controls"] = controls
            result["same_fixed_geometry_controls_as_baseline"] = controls == baseline_control
            result["pdic_index"] = row["pdic_index"]
            result["initial_source_xy"] = list(row["source_xy"])
            result["final_source_xy"] = list(transform.canonical_to_source_point(
                result["x"], result["final_y"], size))
        results.append({"name": name, "effective_settings": effective, "trajectory": report})
    return {
        "format": "picture-capture-existing-marker-study-v1",
        "plan_sha256": digest(raw), "input_sha256": hashes, "revision": plan["revision"],
        "project": doc["project"], "page": doc["page"], "split": split,
        "reviewer": doc["reviewer"], "source_size": list(size), "transform": transform.kind,
        "max_steps": plan["max_steps"], "configurations": results,
        "limitations": [
            "Fixed caller-declared canonical geometry and effective leaf settings.",
            "Source transform and grayscale only; not production normalization, LayoutRows or Profile resolution.",
            "Reviewer provenance is declared, not independently authenticated.",
            "No PDIC or companion writes, no production save guard or automatic selection.",
            "Repeated leaf proposals are hypothetical and need not match a full project refinement.",
            "Derived fixed-geometry control equality is not empirical sensitivity; every trajectory still runs.",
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
        # Serialize before creating the output; existing files are never overwritten.
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(payload + "\n")
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
