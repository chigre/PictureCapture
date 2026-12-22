#!/usr/bin/env python3
"""Offline score-only ablation on explicitly labelled, frozen primitive snapshots.

No engine invocation, production setting writes, PDIC writes, cache conversion,
automatic label generation or threshold selection. Not end-to-end OCR accuracy.
"""
from __future__ import annotations

import argparse
from dataclasses import fields, replace
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from picture_capture.ocr.candidate_scoring import CandidateScoreFeatures, score_candidate
from picture_capture.ocr.engine_quality_scoring import EngineQualityFeatures, score_engine_quality


CANDIDATE_ABLATIONS = {
    "baseline": (),
    **{"without_" + f.name: (f.name,) for f in fields(CandidateScoreFeatures)},
    "without_tail": ("selected_pos", "selected_inflection", "selected_variant",
                     "selected_pronunciation", "selected_descriptor"),
    "without_visual": ("large", "bold", "separated", "cjk_candidate_right_sparse"),
}
QUALITY_ABLATIONS = {
    "baseline": {},
    "without_candidate_score": {"score": 0.0},
    "without_confidence": {"confidence": 0.0},
    "without_acceptance_bonus": {"accepted": False},
    "without_structure_bonus": {"structural_cue": False},
    "without_visual_bonus": {"strong_visual_fallback": False},
    "without_peer_bonus": {"peer_typography_match": False},
    "without_boundary_bonus": {"boundary_present": False, "boundary_strength": 0.0},
    "without_repair_penalty": {"repair_count": 0},
    "without_acceptance_and_structure_bonus": {"accepted": False, "structural_cue": False},
    "without_correlated_extra_cues": {"accepted": False, "structural_cue": False,
                                     "strong_visual_fallback": False,
                                     "peer_typography_match": False},
}
DEFAULT_THRESHOLDS = (0.0, 1.0, 3.0, 5.5, 7.0, 9.0, 12.0)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _snapshot(cls, value):
    names = {f.name for f in fields(cls)}
    _require(isinstance(value, dict) and set(value) == names,
             f"{cls.__name__}: exact snapshot fields required")
    for name, item in value.items():
        if cls is EngineQualityFeatures and name in {"score", "confidence", "boundary_strength"}:
            _require(_finite_number(item), f"{name}: finite numeric value required")
            if name != "score":
                _require(0 <= item <= 1, f"{name}: expected 0..1")
        elif cls is EngineQualityFeatures and name == "repair_count":
            _require(type(item) is int and item >= 0, "repair_count: nonnegative int required")
        else:
            _require(type(item) is bool, f"{name}: explicit bool required")
    return cls(**value)


def _nonblank(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def load_rows(payload):
    _require(isinstance(payload, dict) and payload.get("format") == "picture-capture-score-study-v1",
             "unsupported study format")
    dataset_kind = payload.get("dataset_kind")
    _require(dataset_kind in ("synthetic", "human_reviewed"), "declare dataset_kind")
    raw = payload.get("rows")
    _require(isinstance(raw, list) and raw, "rows must be nonempty")
    group_splits, ids, rows = {}, set(), []
    for item in raw:
        _require(isinstance(item, dict), "row must be an object")
        for key in ("id", "project", "page", "stratum"):
            _require(_nonblank(item.get(key)), f"row needs a nonblank {key}")
        split = item.get("split")
        _require(split in ("development", "validation"), "invalid split")
        project = item["project"]
        _require(group_splits.setdefault(project, split) == split,
                 f"project leakage across splits: {project}")
        _require(item["id"] not in ids, f"duplicate case id: {item['id']}")
        ids.add(item["id"])
        expected_source = "manual_review" if dataset_kind == "human_reviewed" else "synthetic_fixture"
        _require(item.get("label_source") == expected_source,
                 "label_source must be explicit; OCR decisions and saved-PDIC proximity are not truth")
        row = {key: item[key] for key in ("id", "project", "page", "stratum", "split")}
        row["kind"] = item.get("kind")
        if row["kind"] == "candidate":
            _require(type(item.get("is_headword")) is bool, "explicit candidate label required")
            row["label"] = item["is_headword"]
            row["features"] = _snapshot(CandidateScoreFeatures, item.get("features"))
        elif row["kind"] == "quality_pair":
            _require(type(item.get("left_correct")) is bool and type(item.get("right_correct")) is bool,
                     "both engine correctness labels required")
            row["left_correct"] = item["left_correct"]
            row["right_correct"] = item["right_correct"]
            row["left"] = _snapshot(EngineQualityFeatures, item.get("left"))
            row["right"] = _snapshot(EngineQualityFeatures, item.get("right"))
        else:
            raise ValueError("unsupported row kind")
        rows.append(row)
    _require(set(group_splits.values()) == {"development", "validation"},
             "development and independent validation projects are required")
    return dataset_kind, rows


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _candidate_summary(rows, thresholds):
    output = []
    for name, removed in CANDIDATE_ABLATIONS.items():
        scored = [(row["label"], score_candidate(row["features"]),
                   score_candidate(replace(row["features"], **{key: False for key in removed})))
                  for row in rows]
        for threshold in thresholds:
            tp = fp = tn = fn = changed = 0
            for label, baseline, score in scored:
                selected = score >= threshold
                changed += selected != (baseline >= threshold)
                tp += label and selected
                fp += not label and selected
                tn += not label and not selected
                fn += label and not selected
            output.append({
                "variant": name, "threshold": threshold, "n": len(scored),
                "tp": tp, "fp": fp, "tn": tn, "fn": fn, "changed_vs_baseline": changed,
                "sensitivity": _ratio(tp, tp + fn), "specificity": _ratio(tn, tn + fp),
                "precision": _ratio(tp, tp + fp), "f1": _ratio(2 * tp, 2 * tp + fp + fn),
            })
    return output


def _winner(left, right):
    return "left" if left > right else "right" if right > left else "tie"


def _quality_summary(rows):
    output = []
    for name, changes in QUALITY_ABLATIONS.items():
        correct = incorrect = ties = both = neither = changed = 0
        for row in rows:
            left, right = row["left"], row["right"]
            winner = _winner(score_engine_quality(replace(left, **changes)),
                             score_engine_quality(replace(right, **changes)))
            baseline = _winner(score_engine_quality(left), score_engine_quality(right))
            changed += winner != baseline
            lc, rc = row["left_correct"], row["right_correct"]
            if lc and rc:
                both += 1
            elif not lc and not rc:
                neither += 1
            elif winner == "tie":
                ties += 1
            elif winner == ("left" if lc else "right"):
                correct += 1
            else:
                incorrect += 1
        decisive = correct + incorrect + ties
        output.append({
            "variant": name, "n": len(rows), "decisive_pairs": decisive,
            "both_correct": both, "neither_correct": neither,
            "correct_rankings": correct, "incorrect_rankings": incorrect,
            "ties_on_decisive_pairs": ties, "changed_vs_baseline": changed,
            "correct_fraction_including_ties": _ratio(correct, decisive),
            "accuracy_among_ranked": _ratio(correct, correct + incorrect),
            "ranking_coverage": _ratio(correct + incorrect, decisive),
        })
    return output


def evaluate(payload, thresholds=DEFAULT_THRESHOLDS):
    dataset_kind, rows = load_rows(payload)
    thresholds = tuple(thresholds)
    _require(bool(thresholds) and all(_finite_number(t) and 0 <= t <= 12 for t in thresholds),
             "thresholds must be finite within current UI range 0..12")
    thresholds = sorted(set(float(t) for t in thresholds))
    cohorts = []
    for split in ("development", "validation"):
        subset = [r for r in rows if r["split"] == split]
        strata = [None] + sorted({r["stratum"] for r in subset})
        for stratum in strata:
            group = subset if stratum is None else [r for r in subset if r["stratum"] == stratum]
            candidates = [r for r in group if r["kind"] == "candidate"]
            quality = [r for r in group if r["kind"] == "quality_pair"]
            cohorts.append({
                "split": split, "stratum": stratum,
                "projects": len({r["project"] for r in group}),
                "pages": len({(r["project"], r["page"]) for r in group}),
                "candidate_rows": len(candidates), "quality_pairs": len(quality),
                "candidate_score_only": _candidate_summary(candidates, thresholds) if candidates else [],
                "quality_ranking_only": _quality_summary(quality) if quality else [],
            })
    return {
        "format": "picture-capture-score-study-result-v1",
        "dataset_kind": dataset_kind, "thresholds": thresholds, "cohorts": cohorts,
        "limitations": [
            "Frozen candidate pool; score-only classifier is not production acceptance or page-level recall.",
            "Quality q ranking alone is not multi-engine arbitration, voting or final marker accuracy.",
            "Ablations remove terms from score arithmetic, not parser gates or independent safety rules.",
            "Labels are caller-declared; this tool cannot certify their independence or correctness.",
            "Project splits prevent declared-project overlap only; duplicated editions/scans require external audit.",
            "No threshold selection, fitting, confidence calibration, or validated practical range.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--threshold", type=float, action="append")
    args = parser.parse_args()
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        result = evaluate(payload, args.threshold if args.threshold is not None else DEFAULT_THRESHOLDS)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
