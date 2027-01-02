#!/usr/bin/env python3
"""Prepare a read-only whole-page audit of the first N project scans.

Saved PDIC points are observations, never reference truth. No OCR or automatic
drawing is run. All output is written to a new directory outside the project.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter
import csv
import hashlib
from html import escape
import io
import json
from pathlib import Path

from PIL import Image, ImageOps

from picture_capture.io.formats import parse_pdic_bytes, pdic_path
from picture_capture.models import project_page_images


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _write_json(path: Path, value) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def _page_report(page: Path, number: int, output: Path, project: str, split: str, transform: str):
    row = {"sequence": number, "page": page.name, "review_status": "unreviewed",
           "image_sha256": None, "pdic_sha256": None, "saved_markers": None,
           "duplicate_coordinates": None, "out_of_bounds": None,
           "blank_words": None, "errors": [], "review_html": None}
    name = f"{number:04d}"
    image_raw = page.read_bytes()
    row["image_sha256"] = _digest(image_raw)
    with Image.open(io.BytesIO(image_raw)) as image:
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError("multi-frame scan requires explicit page selection")
        width, height = image.size
        with ImageOps.grayscale(image) as gray:
            buffer = io.BytesIO()
            gray.save(buffer, format="PNG")
    image_data = base64.b64encode(buffer.getvalue()).decode("ascii")
    sidecar = pdic_path(page)
    row["pdic"] = str(sidecar.name)
    entries = None
    try:
        raw = sidecar.read_bytes()
        row["pdic_sha256"] = _digest(raw)
        entries = parse_pdic_bytes(sidecar, raw)
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        row["errors"].append(f"PDIC: {type(exc).__name__}: {exc}")
    if entries is not None:
        counts = Counter((e.x, e.y) for e in entries)
        row["saved_markers"] = len(entries)
        row["duplicate_coordinates"] = sum(n - 1 for n in counts.values())
        row["out_of_bounds"] = sum(not (0 <= e.x < width and 0 <= e.y < height) for e in entries)
        row["blank_words"] = sum(not e.word.strip() for e in entries)
    # Crosshairs denote actual saved points, not inferred column lengths.
    markers = []
    table = []
    radius = max(3, round(width / 500))
    for idx, entry in enumerate(entries or [], 1):
        valid = 0 <= entry.x < width and 0 <= entry.y < height
        if valid:
            x, y = entry.x, entry.y
            markers.append(
                f'<path d="M {x-radius} {y} H {x+radius*5} M {x} {y-radius} V {y+radius}" '
                f'stroke="#e00025" stroke-width="{max(2, radius//2)}" fill="none"><title>'
                f'{idx}: {escape(entry.word)} ({x}, {y})</title></path>'
            )
        table.append(f"<tr><td>{idx}</td><td>{escape(entry.word)}</td><td>{entry.x}</td>"
                     f"<td>{entry.y}</td><td>{'OK' if valid else '越界'}</td></tr>")
    errors = "<p>" + escape("; ".join(row["errors"])) + "</p>" if row["errors"] else ""
    html = f"""<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{escape(page.name)} · 逐页审核</title>
<style>body{{font:16px system-ui,sans-serif;margin:16px}}svg{{display:block;width:100%;height:auto}}
#hide:checked ~ svg .points{{display:none}}#actual:checked ~ svg{{width:{width}px;max-width:none}}
td,th{{padding:4px 8px;border:1px solid #bbb}}table{{border-collapse:collapse}}</style>
<h1>{number}. {escape(page.name)}</h1><p><a href="index.html">返回总表</a> · 原图 {width} × {height} px</p>
<p>红色十字为原 PDIC 坐标，不是真值；逐栏核对漏线、多线及偏移。空白文字不代表漏线。</p>{errors}
<input type="checkbox" id="hide"><label for="hide">隐藏已有标记</label>
<input type="checkbox" id="actual"><label for="actual">原始像素尺寸</label>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">
<image href="data:image/png;base64,{image_data}" width="{width}" height="{height}"/>
<g class="points">{''.join(markers)}</g></svg>
<table><thead><tr><th>序号</th><th>词条</th><th>X</th><th>Y</th><th>坐标</th></tr></thead>
<tbody>{''.join(table)}</tbody></table></html>"""
    review_path = output / f"{name}.html"
    with review_path.open("x", encoding="utf-8") as stream:
        stream.write(html)
    row["review_html"] = review_path.name
    _write_json(output / f"{name}_reference.json", {
        "format": "picture-capture-page-reference-v1",
        "project": project, "page": page.name, "stratum": "dictionary",
        "split": split, "image_sha256": row["image_sha256"], "source_size": [width, height],
        "reviewer": "", "label_source": "independent_manual_review",
        "complete_page_reviewed": False, "transform": transform, "lanes": [], "markers": [],
    })
    return row


def prepare(project_dir: Path, output: Path, *, limit: int, split: str, transform: str):
    project_dir, output = project_dir.resolve(), output.resolve()
    if not project_dir.is_dir() or limit < 1:
        raise ValueError("valid project directory and positive page limit required")
    if output == project_dir or project_dir in output.parents:
        raise ValueError("audit output must be outside the original project")
    pages = project_page_images(project_dir)[:limit]
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    stems = Counter(p.stem.casefold() for p in pages)
    for number, page in enumerate(pages, 1):
        try:
            if stems[page.stem.casefold()] > 1:
                raise ValueError("ambiguous shared PDIC stem")
            row = _page_report(page, number, output, project_dir.name, split, transform)
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            row = {"sequence": number, "page": page.name, "review_status": "unreviewed",
                   "errors": [f"{type(exc).__name__}: {exc}"], "review_html": None}
        rows.append(row)
    report = {"format": "picture-capture-dictionary-review-v1", "requested_pages": limit,
              "available_pages": len(pages), "prepared_pages": sum(bool(r["review_html"]) for r in rows),
              "pages_with_errors": sum(bool(r["errors"]) for r in rows),
              "human_reviewed_pages": 0, "page_results": rows,
              "warning": "Saved markers and structural flags are not ground truth; no detector accuracy or parameter conclusions."}
    _write_json(output / "manifest.json", report)
    with (output / "review.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["sequence", "page", "saved_markers", "duplicate_coordinates", "out_of_bounds",
                         "blank_words", "review_status", "missed", "extra", "misplaced", "suspected_cause", "notes"])
        for row in rows:
            writer.writerow([row["sequence"], row["page"], row.get("saved_markers"), row.get("duplicate_coordinates"),
                             row.get("out_of_bounds"), row.get("blank_words"), "unreviewed", "", "", "", "", ""])
    links = []
    for row in rows:
        label = escape(row["page"])
        if row["review_html"]:
            label = f'<a href="{row["review_html"]}">{label}</a>'
        links.append(f'<tr><td>{row["sequence"]}</td><td>{label}</td><td>{row.get("saved_markers") if row.get("saved_markers") is not None else "未知"}</td>'
                     f'<td>{escape("; ".join(row["errors"]))}</td><td>待人工审核</td></tr>')
    with (output / "index.html").open("x", encoding="utf-8") as stream:
        stream.write('<!doctype html><html lang="zh-Hans"><meta charset="utf-8"><title>词典逐页审核</title>'
                     '<h1>词典逐页审核</h1><p>所有页面均待人工审核；坐标异常只是线索，不是误检或漏检结论。</p>'
                     f'<p>请求 {limit} 页，找到 {len(pages)} 页，已生成 {report["prepared_pages"]} 页，'
                     f'存在读取问题 {report["pages_with_errors"]} 页。</p>'
                     '<table border="1"><thead><tr><th>序号</th><th>页面</th><th>已有线数</th><th>读取问题</th><th>审核状态</th></tr></thead>'
                     f'<tbody>{"".join(links)}</tbody></table></html>')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--split", required=True, choices=("development", "validation"))
    parser.add_argument("--transform", required=True, choices=("identity", "mirror_x", "rotate_ccw90", "rotate_cw90"))
    args = parser.parse_args()
    result = prepare(args.project, args.output, limit=args.limit, split=args.split, transform=args.transform)
    print(f'{result["prepared_pages"]}/{result["requested_pages"]} pages prepared; '
          f'{result["pages_with_errors"]} with errors; 0 independently reviewed.')
    return 0 if result["available_pages"] == args.limit and not result["pages_with_errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
