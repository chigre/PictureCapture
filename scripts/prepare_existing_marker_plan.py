#!/usr/bin/env python3
"""Prepare a frozen existing-marker page plan from a completed review.

Preflight reuses the runner's exact parser, image transform and geometry
validation. It does not execute any refinement, including validation pages.
All supplied input files remain read-only; the plan uses local absolute paths.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from evaluate_page_detection_study import digest, nonblank, require, strict_json
from run_existing_marker_study import prepare_frozen


def build_plan(image, pdic, reference, effective_settings, configurations,
               *, revision, max_steps):
    paths = {key: Path(value).resolve(strict=True) for key, value in (
        ("image", image), ("pdic", pdic), ("reference", reference),
        ("effective_settings", effective_settings))}
    inputs = {key: path.read_bytes() for key, path in paths.items()}
    review = strict_json(inputs["reference"])
    require(isinstance(review, dict) and review.get("split") in
            ("development", "validation"), "reference split required")
    plan = {
        "format": "picture-capture-existing-marker-plan-v1",
        "revision": revision, "max_steps": max_steps, "transform": review.get("transform"),
        "configurations": configurations,
        **{key: {"path": str(path), "sha256": digest(inputs[key])}
           for key, path in paths.items()},
    }
    # Re-read only through the frozen-byte contract. Any intervening change
    # fails preflight rather than silently updating the committed digest.
    raw = json.dumps(plan, ensure_ascii=True, allow_nan=False).encode("utf-8")
    prepare_frozen(raw, Path.cwd(), split=review["split"])
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("pdic", type=Path)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--effective-settings", type=Path, required=True)
    parser.add_argument("--configurations", type=Path, required=True,
                        help="JSON array of baseline and one-factor variants")
    parser.add_argument("--revision", required=True)
    parser.add_argument("--max-steps", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        require(nonblank(args.revision), "revision required")
        plan = build_plan(args.image, args.pdic, args.reference,
                          args.effective_settings, strict_json(args.configurations.read_bytes()),
                          revision=args.revision, max_steps=args.max_steps)
        payload = json.dumps(plan, ensure_ascii=True, indent=2, allow_nan=False)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(payload + "\n")
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
