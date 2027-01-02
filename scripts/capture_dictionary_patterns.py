#!/usr/bin/env python3
"""Read-only batch capture of the actual visual marker workflow."""
from __future__ import annotations

import argparse
import csv
import hashlib
from html import escape
import json
from pathlib import Path
from time import perf_counter

from picture_capture.detection.dictionary_patterns import role_thresholds
from picture_capture.models import AppSettings, project_page_images
from picture_capture.persistence.dictionary_patterns import FILENAME, read_patterns
from picture_capture.ui.dictionary_marker_workflow import _analyse_dictionary_page


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(row):
    """Serialize proposed additions only, not the existing sidecar bytes."""
    section = row.get("section_candidate")
    count = int(row.get("auxiliary_count", 0))
    return {
        "status": row["status"],
        "error": row.get("error"),
        "warnings": list(row.get("pattern_warnings", [])),
        "auxiliary_count": count,
        "auxiliary": list(row.get("review_auxiliary", [])),
        "section": ({k: section[k] for k in ("top_v","bottom_v","score","glyph_box")}
                    if section else None),
        "section_skip": row.get("section_skip"),
        "layout_transform": row.get("layout_transform"),
        "canonical_size": row.get("canonical_size"),
        "raw_matches": row.get("raw_matches"),
        "ordinary_conflicts": list(row.get("ordinary_conflicts", [])),
        "ordinary_pdic_sha256": row.get("ordinary_pdic_sha256"),
    }


def run(project: Path, settings_path: Path, output: Path, *, revision: str,
        limit=100, mode="both", thresholds=()):
    project, settings_path, output = map(lambda p: Path(p).resolve(), (project,settings_path,output))
    if not project.is_dir() or limit < 1 or not revision.strip():
        raise ValueError("project directory, positive limit and revision are required")
    if output == project or project in output.parents:
        raise ValueError("output must be outside source project")
    if mode not in ("both","auxiliary","section"):
        raise ValueError("invalid mode")
    config_path = project / FILENAME
    settings_hash, config_hash = digest(settings_path), digest(config_path)
    settings = AppSettings.from_json(settings_path)
    samples, baseline = read_patterns(project)
    required = {"auxiliary","section"} if mode == "both" else {mode}
    if not required.issubset({s["role"] for s in samples}):
        raise ValueError("missing required glyph samples")
    role_thresholds(baseline)
    if isinstance(baseline,dict) and mode != "both":
        baseline = baseline[mode]
    values = [baseline]
    for value in map(float, thresholds):
        role_thresholds(value)
        if value not in values:
            values.append(value)
    if len(values)>9:
        raise ValueError("at most nine threshold configurations")
    if digest(settings_path)!=settings_hash or digest(config_path)!=config_hash:
        raise RuntimeError("configuration changed while loading")
    pages = project_page_images(project)[:limit]
    output.mkdir(parents=True,exist_ok=False)
    report = {"format":"picture-capture-visual-marker-capture-v1",
              "project":project.name,"revision":revision,"settings_sha256":settings_hash,
              "pattern_sha256":config_hash,"requested_pages":limit,"available_pages":len(pages),
              "mode":mode,"thresholds":values,"complete":False,"pages":[],
              "warning":"Proposals are not independently verified ground truth. No accuracy or optimal threshold claim."}
    for index,page in enumerate(pages):
        page_result={"page":page.name,"index":index,"image_sha256":None,"runs":[]}
        try:
            page_result["image_sha256"]=digest(page)
        except OSError as exc:
            page_result["error"]=str(exc)
        for threshold in values:
            start=perf_counter()
            if page_result.get("error"):
                row={"status":"error","error":page_result["error"]}
            else:
                row=_analyse_dictionary_page(page,settings,index,mode,samples,threshold)
            row=summarize(row)
            row.update(threshold=threshold,wall_ms=round((perf_counter()-start)*1000,2))
            page_result["runs"].append(row)
        if page_result["image_sha256"] is not None:
            try:
                unchanged=digest(page)==page_result["image_sha256"]
            except OSError:
                unchanged=False
            if not unchanged:
                for row in page_result["runs"]:
                    row["status"]="error"
                    row["error"]="source image changed during threshold sweep"
                    row["auxiliary_count"]=0
                    row["auxiliary"]=[]
                    row["section"]=None
                    row["raw_matches"]=None
                    row["ordinary_conflicts"]=[]
                    row["ordinary_pdic_sha256"]=None
        report["pages"].append(page_result)
    report["complete"]=(len(pages)==limit and all(
        row["status"]=="ok" for p in report["pages"] for row in p["runs"]))
    try:
        report["configuration_unchanged"]=(digest(settings_path)==settings_hash and digest(config_path)==config_hash)
    except OSError:
        report["configuration_unchanged"]=False
    report["complete"] &= report["configuration_unchanged"]
    with (output/"report.json").open("x",encoding="utf-8") as stream:
        json.dump(report,stream,ensure_ascii=False,allow_nan=False,indent=2)
    with (output/"review.csv").open("x",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(["page","threshold","status","auxiliary_count","section_top_v",
                         "section_skip","wall_ms","warnings","error","manual_missed","manual_extra","notes"])
        for p in report["pages"]:
            for row in p["runs"]:
                section=row["section"]
                writer.writerow([p["page"],row["threshold"],row["status"],row["auxiliary_count"],
                                 section["top_v"] if section else "",row["section_skip"],row["wall_ms"],
                                 "; ".join(row["warnings"]),row["error"],"","",""])
    # Coordinate evidence is reviewable without exposing a project filesystem
    # path in a browser or copying scans into a second directory.
    with (output/"index.html").open("x",encoding="utf-8") as stream:
        stream.write('<!doctype html><html lang="zh-Hans"><meta charset="utf-8">'
                     '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
                     '<title>纯图案匹配试跑</title><h1>纯图案匹配试跑 · 待人工核对</h1>'
                     '<p>只记录新增候选；已有辅助线和Section不算新增。未修改词典项目。</p>'
                     '<table border="1"><tr><th>页面</th><th>相似度</th><th>状态</th><th>辅助线（栏, Y, 分数）</th>'
                     '<th>Section Y</th><th>警告</th></tr>')
        for p in report["pages"]:
            for row in p["runs"]:
                aux=", ".join(f"({a['column']+1}, {a['top_v']}, {a['score']:.3f})" for a in row["auxiliary"])
                sec=row["section"]
                fields=[p["page"],row["threshold"],row["status"],aux,
                        sec["top_v"] if sec else row["section_skip"] or "",
                        "; ".join(row["warnings"]+[row["error"]] if row["error"] else row["warnings"])]
                stream.write("<tr>"+"".join("<td>"+escape(str(v))+"</td>" for v in fields)+"</tr>")
        stream.write("</table></html>")
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("--settings",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--limit",type=int,default=100)
    parser.add_argument("--mode",choices=("both","auxiliary","section"),default="both")
    parser.add_argument("--threshold",type=float,action="append",default=[])
    args=parser.parse_args()
    report=run(args.project,args.settings,args.output,revision=args.revision,
               limit=args.limit,mode=args.mode,thresholds=args.threshold)
    print(f'{report["available_pages"]}/{report["requested_pages"]} pages; '
          f'{len(report["thresholds"])} configurations; complete={report["complete"]}')
    return 0 if report["complete"] else 1


if __name__=="__main__":
    raise SystemExit(main())
