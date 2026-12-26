#!/usr/bin/env python3
"""Independent full-page marker evaluation, separate from candidate-score studies.

All annotations use original source pixels. Local standalone detector only.
No project/cache/PDIC writes; no automatic ground truth or parameter tuning.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import io
import json
import math
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from collect_ocr_score_study import digest, require, strict_json
from study_runtime_evidence import observe_runtime
from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.quality.ordered_marker_matching import match_ordered_markers
from picture_capture.quality.performance_metrics import timing_summary_ms

MODES = ("left_edge", "paddleocr", "combined")
AXES = ("identity", "mirror_x", "rotate_ccw90", "rotate_cw90")
from study_parameter_schema import STUDY_RANGES, INTEGER_FIELDS


def validate_overrides(overrides):
    require(isinstance(overrides, dict), "overrides must be an object")
    for name, value in overrides.items():
        require(name in STUDY_RANGES, "field not enabled for experiment: " + name)
        spec = STUDY_RANGES[name]
        if spec is bool:
            valid = type(value) is bool
        elif isinstance(spec[0], str):
            valid = type(value) is str and value in spec
        else:
            valid = (type(value) in ((int,) if name in INTEGER_FIELDS else (int, float))
                     and math.isfinite(value) and spec[0] <= value <= spec[1])
        require(valid, "experimental value outside bounds/type: " + name)
    return dict(overrides)


def apply_study_overrides(settings, overrides):
    """Apply typed overrides after migration; no production settings writes."""
    for name, value in validate_overrides(overrides).items():
        setattr(settings, name, value if isinstance(value, (bool, str)) or name in INTEGER_FIELDS
                else float(value))
    return settings


def nonblank(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def sha256(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def image_identity(path):
    from PIL import Image
    raw = Path(path).read_bytes()
    with Image.open(io.BytesIO(raw)) as opened:
        size = list(opened.size)
    return raw, {"image_sha256": digest(raw), "source_size": size}


def annotation_template(args):
    _, identity = image_identity(args.image)
    return {
        "format": "picture-capture-page-reference-v1",
        **identity, "project": args.project, "page": args.page,
        "split": args.split, "stratum": args.stratum,
        "reviewer": "", "label_source": "independent_manual_review",
        "complete_page_reviewed": False, "transform": args.transform,
        "lanes": [], "markers": [],
    }


def _size(value):
    require(isinstance(value, list) and len(value) == 2 and
            all(type(v) is int and v > 0 for v in value), "invalid source size")
    return tuple(value)


def _xy(row, size):
    xy = row.get("source_xy")
    require(isinstance(xy, list) and len(xy) == 2 and
            all(type(v) is int and 0 <= v < limit for v, limit in zip(xy, size)),
            "invalid source marker")
    return tuple(xy)


def _identity(doc):
    require(all(nonblank(doc.get(k)) for k in ("project", "page", "stratum")),
            "missing page identity")
    require(doc.get("split") in ("development", "validation"), "invalid split")
    require(sha256(doc.get("image_sha256")), "invalid image digest")
    return (doc["project"], doc["page"], doc["split"], doc["stratum"],
            doc["image_sha256"], _size(doc.get("source_size")))


def _overlap(a, b):
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _lane_for(xy, lanes):
    x, y = xy
    return next((key for key, (x0, y0, x1, y1) in lanes.items()
                 if x0 <= x < x1 and y0 <= y < y1), None)


def _markers(rows, size):
    require(isinstance(rows, list), "markers must be a list")
    ids = set()
    output = []
    for row in rows:
        require(isinstance(row, dict) and nonblank(row.get("id")), "invalid marker ID")
        require(row["id"] not in ids, "duplicate marker ID")
        ids.add(row["id"])
        require(isinstance(row.get("word"), str), "marker word must be a string")
        output.append((row, _xy(row, size)))
    return output


def validate_reference(doc):
    require(isinstance(doc, dict) and doc.get("format") == "picture-capture-page-reference-v1",
            "invalid independent reference format")
    identity = _identity(doc)
    require(doc.get("label_source") == "independent_manual_review" and
            nonblank(doc.get("reviewer")) and doc.get("complete_page_reviewed") is True,
            "independent reviewer and complete page review required")
    require(doc.get("transform") in AXES, "invalid independent transform")
    size = identity[-1]
    lanes = {}
    require(isinstance(doc.get("lanes"), list), "invalid lanes")
    for lane in doc["lanes"]:
        require(isinstance(lane, dict) and nonblank(lane.get("id")) and
                lane["id"] not in lanes, "invalid or duplicate lane ID")
        box = lane.get("source_box")
        require(isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box),
                "invalid lane box")
        require(0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1],
                "lane outside source image")
        require(not any(_overlap(box, other) for other in lanes.values()), "overlapping lanes")
        lanes[lane["id"]] = box
    markers = _markers(doc.get("markers"), size)
    seen = set()
    for row, xy in markers:
        require(xy not in seen, "duplicate reference source point")
        seen.add(xy)
        require(row.get("lane") in lanes and _lane_for(xy, lanes) == row["lane"],
                "reference marker outside declared lane")
    return identity, lanes, markers


def capture(args):
    from PIL import Image
    from picture_capture.models import AppSettings
    from picture_capture.processing import detect_entries
    from picture_capture.ocr.channel_policy import explicit_engine_selection
    from picture_capture import paddle_headwords_core as core

    require(args.page_index >= 0 and nonblank(args.revision) and nonblank(args.config),
            "page index, revision and configuration label required")
    require(not args.profile or args.rules, "custom Profile requires explicit rules file")
    raw, identity = image_identity(args.image)
    settings_raw = args.settings.read_bytes()
    rules_raw = args.rules.read_bytes() if args.rules else None
    profile_raw = args.profile.read_bytes() if args.profile else None
    reports = []
    original_compact = core.compact_ocr_cache_payload

    def inspect_report(payload):
        for col in payload.get("columns", []):
            for key in ("tesseract", "lens"):
                info = col.get(key, {}) or {}
                require(not info.get("error") and not any(v.get("error") for v in info.get("variants", [])),
                        "partial OCR engine failure; do not publish successful prediction")
            require(not (col.get("lens", {}) or {}).get("attempted"), "remote OCR not permitted")
        reports.append(payload)
        return original_compact(payload)

    with tempfile.TemporaryDirectory(prefix="picture-capture-page-eval-") as temp:
        root = Path(temp)
        settings_path = root / "settings.json"
        settings_path.write_bytes(settings_raw)
        settings = AppSettings.from_json(settings_path)
        overrides = validate_overrides(getattr(args, "overrides", {}))
        baseline_values = {key: getattr(settings, key) for key in STUDY_RANGES}
        apply_study_overrides(settings, overrides)
        paddle, tess, lens = explicit_engine_selection(settings)
        require(lens == "off" and not settings.paddle_enable_lens and
                str(settings.ocr_engine).strip().lower() not in ("lens", "google_lens", "google lens"),
                "disable remote OCR explicitly")
        require(args.mode == "left_edge" or paddle or tess, "enable local OCR")
        settings.detection_method = args.mode
        # The detector may subsequently derive page-specific settings and
        # clamp branch inputs; this hash records its entry snapshot only.
        detector_input_sha256 = digest(json.dumps(asdict(settings), sort_keys=True,
                                                  ensure_ascii=True, allow_nan=False).encode("utf-8"))
        detector_input_values = {key: getattr(settings, key) for key in STUDY_RANGES}
        rule_path = root / "rules.txt" if rules_raw is not None else None
        if rule_path is not None:
            rule_path.write_bytes(rules_raw)
        if profile_raw is not None:
            (root / core.PROFILE_FILENAME).write_bytes(profile_raw)
        with Image.open(io.BytesIO(raw)) as opened:
            image = opened.convert("RGB")
            try:
                start = perf_counter()
                with observe_runtime() as runtime_evidence, patch.object(core, "compact_ocr_cache_payload", inspect_report):
                    entries, _geometry = detect_entries(
                        image, settings,
                        paddle_cache_path=root / "ocr" / "page.json" if args.mode != "left_edge" else None,
                        force_paddle_refresh=True, paddle_filter_rules_path=rule_path,
                        profile_page_index=args.page_index, source_image_path=None,
                    )
                runtime_evidence.final_geometry(_geometry)
                elapsed = (perf_counter() - start) * 1000
            finally:
                image.close()
        require(args.mode == "left_edge" or len(reports) == 1, "expected one complete OCR report")
        markers = [{"id": str(i), "source_xy": [int(e.x), int(e.y)], "word": str(e.word or "")}
                   for i, e in enumerate(entries)]
    result = {
        "format": "picture-capture-page-prediction-v1", **identity,
        "project": args.project, "page": args.page, "stratum": args.stratum, "split": args.split,
        "config": args.config, "mode": args.mode, "revision": args.revision,
        "settings_sha256": digest(settings_raw),
        "detector_input_sha256": detector_input_sha256,
        "study_overrides": overrides,
        "baseline_study_values": baseline_values,
        "detector_input_study_values": detector_input_values,
        "runtime_evidence": runtime_evidence.export(),
        "timing_scope": "instrumented_detector_wall_ms",
        "rules_sha256": digest(rules_raw) if rules_raw is not None else None,
        "profile_sha256": digest(profile_raw) if profile_raw is not None else None,
        "page_index": args.page_index, "timing_ms": elapsed,
        "scope": "standalone page detector; no SECTION/PPP/manual replay; temporary OCR cache",
        "markers": markers,
    }
    validate_prediction(result)
    return result


def validate_prediction(doc):
    require(isinstance(doc, dict) and doc.get("format") == "picture-capture-page-prediction-v1",
            "invalid prediction format")
    identity = _identity(doc)
    require(nonblank(doc.get("config")) and nonblank(doc.get("revision")) and
            doc.get("mode") in MODES and sha256(doc.get("settings_sha256")),
            "missing prediction configuration provenance")
    for key in ("rules_sha256", "profile_sha256"):
        require(doc.get(key) is None or sha256(doc[key]), "invalid optional provenance hash")
    require(type(doc.get("page_index")) is int and doc["page_index"] >= 0, "invalid page index")
    ms = doc.get("timing_ms")
    require(type(ms) in (int, float) and math.isfinite(ms) and ms >= 0, "invalid runtime")
    return identity, _markers(doc.get("markers"), identity[-1])


def _ratio(a, b):
    return a / b if b else None


def _counts(tp, fp, fn):
    return dict(tp=tp, fp=fp, fn=fn, precision=_ratio(tp, tp+fp),
                recall=_ratio(tp, tp+fn), f1=_ratio(2*tp, 2*tp+fp+fn))


def _offset_summary(values):
    if not values:
        return {"n": 0, "median": None, "p95": None, "mean_signed": None}
    absolute = sorted(abs(v) for v in values)
    return {"n": len(values), "median": median(absolute),
            "p95": absolute[math.ceil(.95 * len(absolute))-1],
            "mean_signed": sum(values) / len(values)}


def evaluate_page(reference, prediction, *, tolerance_v, tolerance_u):
    require(all(type(v) is int and v >= 0 for v in (tolerance_v, tolerance_u)),
            "tolerances must be nonnegative source pixels")
    identity, lanes, truth = validate_reference(reference)
    other, predicted = validate_prediction(prediction)
    require(identity == other, "prediction and reference image/page/split mismatch")
    size = identity[-1]
    transform = LayoutTransform(reference["transform"])

    def project(items):
        return [(row, xy, _lane_for(xy, lanes), transform.source_to_canonical_point(*xy, size))
                for row, xy in items]

    p, r = project(predicted), project(truth)
    matches, eligible = [], {}
    used_p, used_r = set(), set()
    for lane in lanes:
        pi = sorted((i for i, item in enumerate(p) if item[2] == lane), key=lambda i: (p[i][3][1], i))
        ri = sorted((i for i, item in enumerate(r) if item[2] == lane), key=lambda i: (r[i][3][1], i))
        edges = []
        for a, i in enumerate(pi):
            pu, pv = p[i][3]
            for b, j in enumerate(ri):
                ru, rv = r[j][3]
                if abs(pu-ru) <= tolerance_u and abs(pv-rv) <= tolerance_v:
                    edges.append((abs(pv-rv), a, b))
                    eligible.setdefault(i, set()).add(j)
        for a, b in match_ordered_markers(len(pi), len(ri), edges):
            i, j = pi[a], ri[b]
            used_p.add(i)
            used_r.add(j)
            pu, pv = p[i][3]
            ru, rv = r[j][3]
            matches.append({"predicted_id": p[i][0]["id"], "reference_id": r[j][0]["id"],
                            "lane": lane, "delta_u": pu-ru, "delta_v": pv-rv,
                            "delta_x": p[i][1][0]-r[j][1][0], "delta_y": p[i][1][1]-r[j][1][1],
                            "word_exact": p[i][0]["word"] == r[j][0]["word"]
                                          if r[j][0]["word"] else None})
    fp = [{"id": item[0]["id"], "source_xy": list(item[1]),
           "outside_lane": item[2] is None,
           "possible_duplicate": bool(eligible.get(i, set()) & used_r)}
          for i, item in enumerate(p) if i not in used_p]
    fn = [{"id": item[0]["id"], "source_xy": list(item[1]), "lane": item[2]}
          for i, item in enumerate(r) if i not in used_r]
    counts = _counts(len(matches), len(fp), len(fn))
    return {"project": identity[0], "page": identity[1], "split": identity[2],
            "stratum": identity[3], "config": prediction["config"], "mode": prediction["mode"],
            "revision": prediction["revision"], "settings_sha256": prediction["settings_sha256"],
            "reference_count": len(r), "predicted_count": len(p), **counts,
            "count_exact_page": not fp and not fn,
            "possible_duplicate_fp": sum(item["possible_duplicate"] for item in fp),
            "outside_lane_fp": sum(item["outside_lane"] for item in fp),
            "exact_duplicate_source_points": len(p)-len({item[1] for item in p}),
            "matches": matches, "false_positives": fp, "false_negatives": fn,
            "offsets": {axis: _offset_summary([m["delta_"+axis] for m in matches]) for axis in "uvxy"},
            "timing_ms": prediction["timing_ms"]}


def evaluate(pairs, *, tolerance_v, tolerance_u):
    pages, seen, project_splits, image_pages, config_pages, config_meta = [], set(), {}, {}, {}, {}
    reference_hashes = {}
    for reference_path, prediction_path in pairs:
        ref_raw = Path(reference_path).read_bytes()
        reference = strict_json(ref_raw)
        prediction = strict_json(Path(prediction_path).read_bytes())
        identity, _, _ = validate_reference(reference)
        project, page, split, _, image_hash, _ = identity
        key = (project, page)
        require(project_splits.setdefault(project, split) == split, "project leakage")
        require(image_pages.setdefault(image_hash, key) == key, "duplicate image across page identities")
        require(reference_hashes.setdefault(key, digest(ref_raw)) == digest(ref_raw),
                "configurations must share exact reference bytes")
        config = prediction.get("config")
        require(nonblank(config), "missing config")
        require((config, key) not in seen, "duplicate configuration/page")
        seen.add((config, key))
        config_pages.setdefault(config, set()).add(key)
        meta = (prediction.get("mode"), prediction.get("revision"))
        require(config_meta.setdefault(config, meta) == meta, "configuration mode/revision changed")
        pages.append(evaluate_page(reference, prediction, tolerance_v=tolerance_v, tolerance_u=tolerance_u))
    require(bool(pages), "no evaluated pages")
    coverage = set(reference_hashes)
    require(all(keys == coverage for keys in config_pages.values()),
            "unbalanced configuration page coverage; compare identical complete page sets")
    summaries = []
    for config in sorted(config_pages):
        for split in ("development", "validation"):
            subset = [p for p in pages if p["config"] == config and p["split"] == split]
            for stratum in [None] + sorted({p["stratum"] for p in subset}):
                group = subset if stratum is None else [p for p in subset if p["stratum"] == stratum]
                if not group:
                    continue
                sums = {k: sum(p[k] for p in group) for k in
                        ("tp", "fp", "fn", "possible_duplicate_fp", "outside_lane_fp",
                         "exact_duplicate_source_points")}
                matches = [m for p in group for m in p["matches"]]
                words = [m["word_exact"] for m in matches if m["word_exact"] is not None]
                summaries.append({"config": config, "split": split, "stratum": stratum,
                                  "pages": len(group), "projects": len({p["project"] for p in group}),
                                  **sums, **_counts(sums["tp"], sums["fp"], sums["fn"]),
                                  "exact_page_rate": sum(p["count_exact_page"] for p in group)/len(group),
                                  "matched_word_exact": _ratio(sum(words), len(words)),
                                  "matched_word_denominator": len(words),
                                  "offsets": {a: _offset_summary([m["delta_"+a] for m in matches]) for a in "uvxy"},
                                  "runtime_ms": timing_summary_ms([p["timing_ms"] for p in group])})
    return {"format": "picture-capture-page-evaluation-v1",
            "tolerance_v": tolerance_v, "tolerance_u": tolerance_u,
            "matching": "independent source lanes, monotone max-cardinality/min-total-abs-V",
            "summaries": summaries, "pages": pages,
            "limitations": ["Completeness and independence are reviewer declarations, not independently proven.",
                            "Possible duplicates are eligible unmatched predictions near matched references, not confirmed duplicates.",
                            "Standalone page pipeline excludes SECTION/PPP/manual replay; runtime is first invocation with temporary cache.",
                            "Configuration names may intentionally use page-specific settings; record these hashes and freeze the protocol.",
                            "No automatic tuning or statistical uncertainty estimates; compare independent projects and fixed tolerances."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("reference-template", "capture"):
        p = sub.add_parser(command)
        p.add_argument("--image", type=Path, required=True)
        for key in ("project", "page", "stratum"):
            p.add_argument("--"+key, required=True)
        p.add_argument("--split", choices=("development", "validation"), required=True)
        if command == "reference-template":
            p.add_argument("--transform", choices=AXES, required=True)
        else:
            for key in ("settings", "rules", "profile"):
                p.add_argument("--"+key, type=Path, required=key == "settings")
            p.add_argument("--mode", choices=MODES, required=True)
            p.add_argument("--revision", required=True)
            p.add_argument("--config", required=True)
            p.add_argument("--page-index", type=int, required=True)
            p.add_argument("--overrides-json", default="{}", help="offline study fields after migration")
    p = sub.add_parser("evaluate")
    p.add_argument("--pair", nargs=2, action="append", type=Path, required=True)
    p.add_argument("--tolerance-v", type=int, required=True)
    p.add_argument("--tolerance-u", type=int, required=True)
    args = parser.parse_args()
    try:
        if args.command == "reference-template":
            result = annotation_template(args)
        elif args.command == "capture":
            args.overrides = validate_overrides(strict_json(args.overrides_json))
            from contextlib import redirect_stdout
            with redirect_stdout(sys.stderr):
                result = capture(args)
        else:
            result = evaluate(args.pair, tolerance_v=args.tolerance_v, tolerance_u=args.tolerance_u)
        print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))
    except (ValueError, OSError, RuntimeError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
