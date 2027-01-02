#!/usr/bin/env python3
"""Collect exact OCR score snapshots in an isolated offline page run, then join manual labels.

Only local OCR, copied settings/Profile/rules, temporary cache, no project writes.
This collects a frozen OCR candidate pool, not page-level detection truth.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import asdict
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
import evaluate_ocr_score_ablation as evaluator


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, allow_nan=False).encode("utf-8")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def coordinate(row, prefix=""):
    x, y = row.get(prefix + "source_x"), row.get(prefix + "source_y")
    require(type(x) is int and type(y) is int and x >= 0 and y >= 0,
            "missing/invalid source coordinate")
    return [x, y]


class Capture:
    """Per-run retained object identities; never join on quantized candidate IDs."""

    def __init__(self):
        self.candidates = {}
        self.qualities = {}
        self.failures = []
        self.reports = []
        self.special_rows = 0

    def filter_call(self, original, scorer_owner, *args, **kwargs):
        snapshots = []
        score = scorer_owner.score_candidate

        def observe(features):
            result = score(features)
            snapshots.append((asdict(features), result))
            return result

        try:
            with patch.object(scorer_owner, "score_candidate", observe):
                entries, rows = original(*args, **kwargs)
            # The production filter appends exactly one row per scored line
            # before projection rescue. Rescue can mutate an earlier row in
            # place OR append a new row; it does not reorder diagnostics.
            observed = [r for r in rows if "meta" not in r]
            special = "chinese_visual_projection_rescue"
            require(len(observed) >= len(snapshots), "candidate score/diagnostic count mismatch")
            meta = [r["meta"] for r in rows if "meta" in r]
            if meta and "line_count" in meta[0]:
                require(meta[0]["line_count"] == len(snapshots),
                        "candidate score/line count mismatch")
            require(all(r.get("parser_stage") == special for r in observed[len(snapshots):]),
                    "candidate score/diagnostic count mismatch")
            for row, (features, result) in zip(observed, snapshots):
                if row.get("parser_stage") == special:
                    # Consume its original snapshot position, but do not
                    # associate the rewritten score/geometry with that score.
                    continue
                require(row.get("score") == round(result, 3), "candidate score/diagnostic order mismatch")
                self.candidates[id(row)] = (row, features, result)
            return entries, rows
        except Exception as exc:
            # Tesseract variant selection can catch exceptions. Never silently
            # publish an incomplete capture in that case.
            self.failures.append(str(exc))
            raise

    def quality_call(self, original, scorer_owner, pair, prefix):
        snapshots = []
        score = scorer_owner.score_engine_quality

        def observe(features):
            result = score(features)
            snapshots.append((asdict(features), result))
            return result

        with patch.object(scorer_owner, "score_engine_quality", observe):
            result = original(pair, prefix)
        require(len(snapshots) == 1 and snapshots[0][1] == result,
                "quality scorer did not produce exactly one matching snapshot")
        key = (id(pair), prefix)
        evidence = (pair, snapshots[0][0], result)
        if key in self.qualities:
            require(self.qualities[key][1:] == evidence[1:], "quality snapshot changed within a pair")
        self.qualities[key] = evidence
        return result

    def report_call(self, original, payload):
        # Retain actual rich report objects before compact persistence.
        self.reports.append(payload)
        return original(payload)

    def rows(self, size):
        require(not self.failures, "capture failed: " + "; ".join(self.failures))
        require(len(self.reports) == 1, "expected one actual pre-compaction OCR page report")
        report = self.reports[0]
        output = []
        self.special_rows = 0
        self.summary = {"columns": len(report["columns"]), "tesseract_skipped_columns": 0,
                        "candidate_rows_by_engine": {"paddle": 0, "tesseract": 0},
                        "quality_pairs": 0}

        def append(row):
            row["ordinal"] = len(output)
            output.append(row)

        def checked_xy(row, prefix=""):
            xy = coordinate(row, prefix)
            require(xy[0] < size[0] and xy[1] < size[1], "source coordinate outside image")
            return xy

        for column in report["columns"]:
            col = column["column"]
            tess = column.get("tesseract", {})
            self.summary["tesseract_skipped_columns"] += bool(tess.get("skipped"))
            require(not tess.get("error"), "Tesseract error: " + str(tess.get("error")))
            require(not any(v.get("error") for v in tess.get("variants", [])),
                    "a Tesseract variant failed; do not silently label a partial run")
            for engine, rows in (("paddle", column.get("candidates", [])),
                                 ("tesseract", tess.get("candidates", []))):
                for row in rows:
                    if "meta" in row:
                        continue
                    if row.get("parser_stage") == "chinese_visual_projection_rescue":
                        self.special_rows += 1
                        continue
                    item = self.candidates.get(id(row))
                    require(item is not None and item[0] is row,
                            "retained candidate has no exact observed score snapshot")
                    _, features, score = item
                    self.summary["candidate_rows_by_engine"][engine] += 1
                    append({"kind": "candidate", "column": col, "engine": engine,
                            "psm": tess.get("psm") if engine == "tesseract" else None,
                            "source_xy": checked_xy(row), "ocr_text": str(row.get("text", "")),
                            "lemma": str(row.get("normalized_headword", "")),
                            "features": features, "score": score})
            for pair in column.get("ocr_y_comparison", []):
                if pair.get("paddle_y") is None or pair.get("tesseract_y") is None:
                    continue
                sides = []
                for prefix in ("paddle", "tesseract"):
                    item = self.qualities.get((id(pair), prefix))
                    require(item is not None and item[0] is pair,
                            "paired engine has no exact quality snapshot")
                    sides.append({"engine": prefix, "source_xy": checked_xy(pair, prefix+"_"),
                                  "lemma": str(pair.get(prefix+"_lemma", "")),
                                  "ocr_text": str(pair.get(prefix+"_text", "")),
                                  "features": item[1], "q": item[2]})
                self.summary["quality_pairs"] += 1
                append({"kind": "quality_pair", "column": col,
                        "left": sides[0], "right": sides[1]})
        require(bool(output), "no score observations captured")
        return output


def capture_page(args):
    # Imports remain local; label preparation/join requires no native OCR.
    from PIL import Image
    from picture_capture.models import AppSettings
    from picture_capture import paddle_headwords_core as core
    from picture_capture.ocr import candidate_filter, pairing_arbitration
    from picture_capture.ocr.channel_policy import explicit_engine_selection
    from picture_capture.processing import detect_entries

    require(args.page_index >= 0, "page_index is zero-based and nonnegative")
    require(all(evaluator._nonblank(x) for x in (args.project, args.page, args.stratum, args.revision)),
            "nonblank project/page/stratum/revision required")
    require(not args.profile or args.rules, "custom Profile requires explicit rules file (may be empty)")
    image_bytes = args.image.read_bytes()
    settings_bytes = args.settings.read_bytes()
    rule_bytes = args.rules.read_bytes() if args.rules else None
    profile_bytes = args.profile.read_bytes() if args.profile else None
    provenance = {
        "image_sha256": digest(image_bytes), "settings_sha256": digest(settings_bytes),
        "rules_sha256": digest(rule_bytes) if rule_bytes is not None else None,
        "profile_sha256": digest(profile_bytes) if profile_bytes is not None else None,
        "revision": args.revision, "page_index": args.page_index,
        "scope": "standalone local OCR page; no SECTION, PPP or manual replay",
    }
    observer = Capture()
    with tempfile.TemporaryDirectory(prefix="picture-capture-score-study-") as temp:
        root = Path(temp)
        settings_path = root / "settings.json"
        settings_path.write_bytes(settings_bytes)
        settings = AppSettings.from_json(settings_path)
        paddle, tess, lens = explicit_engine_selection(settings)
        require(settings.detection_method == "paddleocr", "use explicit OCR-drawing settings, not combined/ordinary")
        require(lens == "off" and (paddle or tess), "local OCR only; disable Lens explicitly")
        rules_path = root / "rules.txt" if rule_bytes is not None else None
        if rules_path is not None:
            rules_path.write_bytes(rule_bytes)
        if profile_bytes is not None:
            (root / core.PROFILE_FILENAME).write_bytes(profile_bytes)
        original_filter = core.filter_headword_records
        original_quality = core._engine_quality
        original_compact = core.compact_ocr_cache_payload
        with Image.open(io.BytesIO(image_bytes)) as opened:
            image = opened.convert("RGB")
            try:
                size = image.size
                with ExitStack() as stack:
                    stack.enter_context(patch.object(core, "filter_headword_records",
                        lambda *a, **k: observer.filter_call(original_filter, candidate_filter, *a, **k)))
                    stack.enter_context(patch.object(core, "_engine_quality",
                        lambda pair, prefix: observer.quality_call(original_quality, pairing_arbitration, pair, prefix)))
                    stack.enter_context(patch.object(core, "compact_ocr_cache_payload",
                        lambda payload: observer.report_call(original_compact, payload)))
                    detect_entries(image, settings, paddle_cache_path=root / "ocr" / "page.json",
                                   force_paddle_refresh=True, paddle_filter_rules_path=rules_path,
                                   profile_page_index=args.page_index, source_image_path=None)
                rows = observer.rows(size)
            finally:
                image.close()
    capture_key = digest(encode({"provenance": provenance, "project": args.project,
                                 "page": args.page, "stratum": args.stratum, "split": args.split,
                                 "rows": rows}))
    for row in rows:
        row["id"] = capture_key + ":" + str(row.pop("ordinal"))
    return {"format": "picture-capture-score-capture-v1", "project": args.project,
            "page": args.page, "stratum": args.stratum, "split": args.split,
            "provenance": provenance, "source_size": list(size), "rows": rows,
            "excluded_special_score_rows": observer.special_rows,
            "capture_summary": observer.summary}


def strict_json(raw):
    def unique_object(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate JSON key: " + key)
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError("non-finite JSON constant: " + value)

    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def read_capture(path):
    raw = Path(path).read_bytes()
    value = strict_json(raw)
    require(isinstance(value, dict) and value.get("format") == "picture-capture-score-capture-v1",
            "invalid capture")
    rows = value.get("rows")
    require(isinstance(rows, list) and rows, "capture has no rows")
    require(all(isinstance(r, dict) and evaluator._nonblank(r.get("id")) and
                r.get("kind") in ("candidate", "quality_pair") for r in rows), "invalid capture rows")
    require(len({r["id"] for r in rows}) == len(rows), "duplicate capture row id")
    return raw, value


def _label_document(raw, capture):
    labels = []
    for row in capture["rows"]:
        label = {"id": row["id"], "include": None, "reason": ""}
        if row["kind"] == "candidate":
            label["is_headword"] = None
        else:
            label.update(same_physical_headword=None, left_correct=None, right_correct=None)
        labels.append(label)
    return {"format": "picture-capture-score-labels-v1", "capture_sha256": digest(raw),
            "reviewer": "", "label_source": "manual_review", "labels": labels}


def label_template(path):
    return _label_document(*read_capture(path))


def review_packet(path):
    """A score/engine-blinded review document compatible with the existing join.

    Text may itself reveal an engine; this is masking, not proof of blinding.
    The packet is never a source of scoring features or of automatic labels.
    """
    raw, capture = read_capture(path)
    packet = _label_document(raw, capture)
    size = capture.get("source_size")
    require(isinstance(size, list) and len(size) == 2 and
            all(type(v) is int and v > 0 for v in size), "missing source image size")

    def observation(row):
        xy = row.get("source_xy")
        require(isinstance(xy, list) and len(xy) == 2 and
                all(type(v) is int and 0 <= v < limit for v, limit in zip(xy, size)),
                "invalid review source coordinate")
        require(all(isinstance(row.get(k), str) for k in ("ocr_text", "lemma")),
                "missing review text")
        return {"source_xy": xy, "ocr_text": row["ocr_text"], "lemma": row["lemma"]}

    for row, label in zip(capture["rows"], packet["labels"]):
        label["observation"] = {"kind": row["kind"], "column": row["column"]}
        if row["kind"] == "candidate":
            label["observation"].update(observation(row))
        else:
            label["observation"].update(left=observation(row["left"]),
                                        right=observation(row["right"]))
    packet["source"] = {"project": capture["project"], "page": capture["page"],
                        "image_sha256": capture["provenance"]["image_sha256"],
                        "size": size}
    return packet


def join_labels(pairs):
    output, captures, seen_pages, seen_images = [], [], set(), set()
    project_splits = {}
    for capture_path, label_path in pairs:
        raw, capture = read_capture(capture_path)
        labels = strict_json(Path(label_path).read_bytes())
        require(isinstance(labels, dict) and labels.get("format") == "picture-capture-score-labels-v1"
                and labels.get("capture_sha256") == digest(raw)
                and labels.get("label_source") == "manual_review"
                and evaluator._nonblank(labels.get("reviewer")), "labels do not identify exact capture/manual reviewer")
        raw_labels = labels.get("labels")
        require(isinstance(raw_labels, list) and all(isinstance(r, dict) and
                evaluator._nonblank(r.get("id")) for r in raw_labels), "invalid labels")
        by_id = {r["id"]: r for r in raw_labels}
        require(len(by_id) == len(raw_labels) and set(by_id) == {r["id"] for r in capture["rows"]},
                "labels must cover each exact capture row once")
        page = (capture["project"], capture["page"])
        split = capture["split"]
        require(all(evaluator._nonblank(x) for x in page) and
                split in ("development", "validation"), "invalid capture project/page/split")
        # Check even wholly excluded pages: exclusion cannot conceal leakage.
        require(project_splits.setdefault(page[0], split) == split,
                "project leakage across captures: " + page[0])
        image_hash = capture["provenance"]["image_sha256"]
        require(isinstance(image_hash, str) and len(image_hash) == 64 and
                all(ch in "0123456789abcdef" for ch in image_hash), "invalid image digest")
        require(page not in seen_pages and image_hash not in seen_images, "duplicate page or image bytes")
        seen_pages.add(page)
        seen_images.add(image_hash)
        included = 0
        exclusions = []
        for row in capture["rows"]:
            label = by_id[row["id"]]
            require(type(label.get("include")) is bool, "every row needs explicit include/exclude")
            if not label["include"]:
                require(evaluator._nonblank(label.get("reason")), "excluded row needs a reason")
                exclusions.append({"id": row["id"], "kind": row["kind"], "reason": label["reason"]})
                continue
            result = {k: capture[k] for k in ("project", "page", "stratum", "split")}
            result.update(id=row["id"], kind=row["kind"], label_source="manual_review",
                          reviewer=labels["reviewer"], capture_sha256=digest(raw))
            if row["kind"] == "candidate":
                require(type(label.get("is_headword")) is bool, "candidate label is unresolved")
                result.update(is_headword=label["is_headword"], features=row["features"])
            else:
                require(label.get("same_physical_headword") is True, "pair identity not confirmed")
                require(type(label.get("left_correct")) is bool and type(label.get("right_correct")) is bool,
                        "both engine correctness labels required")
                result.update(left_correct=label["left_correct"], right_correct=label["right_correct"],
                              left=row["left"]["features"], right=row["right"]["features"])
            output.append(result)
            included += 1
        captures.append({"project": page[0], "page": page[1], "capture_sha256": digest(raw),
                         "provenance": capture["provenance"], "included": included,
                         "excluded": len(capture["rows"]) - included,
                         "exclusions": exclusions,
                         "capture_summary": capture.get("capture_summary"),
                         "excluded_special_score_rows": capture.get("excluded_special_score_rows")})
    study = {"format": "picture-capture-score-study-v1", "dataset_kind": "human_reviewed",
             "rows": output, "captures": captures}
    evaluator.load_rows(study)
    return study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture")
    for name in ("image", "settings", "rules", "profile"):
        capture.add_argument("--"+name, type=Path, required=name in ("image", "settings"))
    for name in ("project", "page", "stratum", "revision"):
        capture.add_argument("--"+name, required=True)
    capture.add_argument("--split", choices=("development", "validation"), required=True)
    capture.add_argument("--page-index", type=int, required=True)
    template = commands.add_parser("labels-template")
    template.add_argument("capture", type=Path)
    packet = commands.add_parser("review-packet")
    packet.add_argument("capture", type=Path)
    join = commands.add_parser("join")
    join.add_argument("--pair", nargs=2, type=Path, action="append", required=True)
    args = parser.parse_args()
    try:
        if args.command == "capture":
            # Native libraries may print to stdout. Keep JSON output clean.
            from contextlib import redirect_stdout
            with redirect_stdout(sys.stderr):
                result = capture_page(args)
        elif args.command == "labels-template":
            result = label_template(args.capture)
        elif args.command == "review-packet":
            result = review_packet(args.capture)
        else:
            result = join_labels(args.pair)
        print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, RuntimeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
