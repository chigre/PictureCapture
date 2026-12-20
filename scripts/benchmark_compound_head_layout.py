"""Read-only, full production ordinary-detector A/B on a private training ZIP.

Example: uv run python scripts/benchmark_compound_head_layout.py --training-zip train.zip
 --reference-csv reference.csv --out results

CSV columns: page, column (1-based), approx_head_top (source-image pixels).
Uses the exported real settings without changing the project or uploading scans.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import replace
import json
from pathlib import Path
import statistics
import tempfile
from time import perf_counter
from zipfile import ZipFile

from PIL import Image


def score(entries, columns, truth, tolerance):
    """One-to-one same-column nearest-coordinate matching."""
    predicted = [(min(range(len(columns)), key=lambda i: abs(columns[i] - e.x)) + 1,
                  int(e.y)) for e in entries] if columns else []
    pairs = sorted((abs(y - target), i, j)
                   for i, (col, y) in enumerate(predicted)
                   for j, (tcol, target) in enumerate(truth)
                   if col == tcol and abs(y - target) <= tolerance)
    used_pred, used_truth, errors = set(), set(), []
    for delta, i, j in pairs:
        if i in used_pred or j in used_truth:
            continue
        used_pred.add(i)
        used_truth.add(j)
        errors.append(delta)
    tp = len(errors)
    return dict(tp=tp, fp=len(entries)-tp, fn=len(truth)-tp,
                precision=tp/max(1, len(entries)), recall=tp/max(1, len(truth)),
                f1=2*tp/max(1, len(entries)+len(truth)),
                median_abs_y=statistics.median(errors) if errors else None,
                max_abs_y=max(errors) if errors else None,
                missing=[row for j, row in enumerate(truth) if j not in used_truth],
                extra=[row for i, row in enumerate(predicted) if i not in used_pred])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-zip", type=Path, required=True)
    parser.add_argument("--reference-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tolerance", type=int, default=20)
    parser.add_argument("--minimum-height-ratio", type=float, default=1.10)
    parser.add_argument("--lane-width-ratio", type=float, default=1.80)
    args = parser.parse_args()
    if args.tolerance < 0:
        parser.error("tolerance must be nonnegative")
    from picture_capture.bootstrap.core import build_core_services
    from picture_capture.models import AppSettings
    from picture_capture.profile.indent_ui import apply_indent_type_label
    from picture_capture.processing import detect_entries
    build_core_services()

    with args.reference_csv.open(encoding="utf-8-sig", newline="") as stream:
        references = list(csv.DictReader(stream))
    pages = sorted({row["page"] for row in references})
    if not pages:
        parser.error("reference CSV has no pages")
    args.out.mkdir(parents=True, exist_ok=True)
    records = []
    with ZipFile(args.training_zip) as archive, tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        settings_path = temp / "settings.json"
        settings_path.write_bytes(archive.read("project_context/picture_capture_settings.json"))
        base = AppSettings.from_json(settings_path)
        base.detection_method = "left_edge"
        base.ordinary_compound_head_enabled = False
        candidate = replace(base, ordinary_compound_head_enabled=True,
                            ordinary_compound_head_min_height_ratio=args.minimum_height_ratio,
                            ordinary_compound_head_lane_width_ratio=args.lane_width_ratio)
        apply_indent_type_label(candidate, "无明显缩进")
        candidate.profile_cjk_allow_single_headword = True
        for page_index, page in enumerate(pages):
            if Path(page).name != page or page in {".", ".."}:
                raise ValueError("page names must be simple filenames without extensions")
            path = temp / (page + ".png")
            path.write_bytes(archive.read("images/" + path.name))
            truth = [(int(row["column"]), int(row["approx_head_top"]))
                     for row in references if row["page"] == page]
            for label, settings in (("baseline", base), ("compound", candidate)):
                trace = {}
                with Image.open(path) as image:
                    started = perf_counter()
                    entries, geometry = detect_entries(
                        image, replace(settings), profile_page_index=page_index,
                        source_image_path=path, debug_trace=trace,
                    )
                    elapsed = perf_counter() - started
                metrics = score(entries, list(geometry.column_starts), truth, args.tolerance)
                result = dict(case=label, page=page, seconds=elapsed, **metrics)
                records.append(result)
                (args.out / f"{page}_{label}.json").write_text(json.dumps(
                    {"metrics": result, "entries": [[e.x, e.y] for e in entries],
                     "stages": trace.get("stages", [])}, ensure_ascii=False, indent=2, default=str),
                    encoding="utf-8")
                print(label, page, metrics["tp"], metrics["fp"], metrics["fn"], flush=True)
    totals = {}
    for case in ("baseline", "compound"):
        subset = [r for r in records if r["case"] == case]
        tp, fp, fn = (sum(r[k] for r in subset) for k in ("tp", "fp", "fn"))
        totals[case] = dict(tp=tp, fp=fp, fn=fn, precision=tp/max(1,tp+fp),
                            recall=tp/max(1,tp+fn), f1=2*tp/max(1,2*tp+fp+fn))
    (args.out / "summary.json").write_text(json.dumps(
        {"tolerance": args.tolerance, "totals": totals, "pages": records},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(totals, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
