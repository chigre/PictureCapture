#!/usr/bin/env python3
"""Evaluate visual marker candidates against independent, complete references."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from picture_capture.quality.ordered_marker_matching import match_ordered_markers


def _validated_markers(markers, size, mode):
    if not isinstance(markers,list):
        raise ValueError("marker list required")
    roles={"auxiliary","section"} if mode=="both" else {mode}
    for row in markers:
        if (not isinstance(row,dict) or row.get("role") not in roles
                or type(row.get("column")) is not int or row["column"]<0
                or type(row.get("top_v")) is not int or not 0<=row["top_v"]<size[1]):
            raise ValueError("invalid marker coordinates or role")
    if sum(r["role"]=="section" for r in markers)>1:
        raise ValueError("only the first SECTION may be evaluated")
    return sorted(markers,key=lambda r:(r["role"],r["column"],r["top_v"]))


def compare(truth, predictions, tolerance):
    edges=[(abs(a["top_v"]-b["top_v"]),i,j)
           for i,a in enumerate(truth) for j,b in enumerate(predictions)
           if (a["role"],a["column"])==(b["role"],b["column"])
           and abs(a["top_v"]-b["top_v"])<=tolerance]
    pairs=match_ordered_markers(len(truth),len(predictions),edges)
    a_used,b_used={i for i,j in pairs},{j for i,j in pairs}
    return {"TP":len(pairs),"FP":len(predictions)-len(pairs),"FN":len(truth)-len(pairs),
            "missed":[a for i,a in enumerate(truth) if i not in a_used],
            "extra":[b for j,b in enumerate(predictions) if j not in b_used],
            "signed_y_errors":[predictions[j]["top_v"]-truth[i]["top_v"] for i,j in pairs]}


def evaluate(capture, reference, *, tolerance):
    if not math.isfinite(tolerance) or tolerance<0:
        raise ValueError("explicit nonnegative pixel tolerance required")
    if capture.get("format")!="picture-capture-visual-marker-capture-v1" or not capture.get("complete"):
        raise ValueError("complete, unchanged capture required")
    if (reference.get("format")!="picture-capture-visual-marker-reference-v1"
            or reference.get("project")!=capture.get("project")
            or reference.get("mode")!=capture.get("mode")
            or reference.get("split") not in ("development","validation")
            or not isinstance(reference.get("reviewer"),str) or not reference["reviewer"].strip()
            or reference.get("label_source")!="independent_manual_review"):
        raise ValueError("independent reference provenance required")
    pages=capture["pages"]
    refs=reference["pages"]
    by_page={r["page"]:r for r in refs}
    if len(by_page)!=len(refs) or len({p["page"] for p in pages})!=len(pages) or set(by_page)!={p["page"] for p in pages}:
        raise ValueError("reference must cover every captured page exactly once")
    output=[]
    for threshold in capture["thresholds"]:
        page_results=[]
        for page in pages:
            ref=by_page[page["page"]]
            if ref.get("complete_page_reviewed") is not True or ref.get("image_sha256")!=page["image_sha256"]:
                raise ValueError("unreviewed page or different image bytes: "+page["page"])
            matches=[r for r in page["runs"] if r["threshold"]==threshold]
            if len(matches)!=1:
                raise ValueError("missing or duplicated threshold run")
            row=matches[0]
            size=row.get("canonical_size")
            if (row.get("status")!="ok" or not isinstance(size,list) or len(size)!=2
                    or any(type(v) is not int or v<=0 for v in size)
                    or ref.get("canonical_size")!=size or ref.get("layout_transform")!=row.get("layout_transform")):
                raise ValueError("incompatible page geometry or failed capture")
            truth=_validated_markers(ref["markers"],size,capture["mode"])
            prediction=_validated_markers(row.get("raw_matches"),size,capture["mode"])
            result=compare(truth,prediction,tolerance)
            result["page"]=page["page"]
            result["by_role"]={role:compare([a for a in truth if a["role"]==role],
                                            [b for b in prediction if b["role"]==role],tolerance)
                               for role in ("auxiliary","section") if capture["mode"] in ("both",role)}
            page_results.append(result)
        def pooled(rows):
            counts={k:sum(r[k] for r in rows) for k in ("TP","FP","FN")}
            tp,fp,fn=(counts[k] for k in ("TP","FP","FN"))
            counts.update(precision=tp/(tp+fp) if tp+fp else None,
                          recall=tp/(tp+fn) if tp+fn else None,
                          F1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None)
            return counts
        output.append({"threshold":threshold,"overall":pooled(page_results),
                       "by_role":{role:pooled([r["by_role"][role] for r in page_results])
                                  for role in ("auxiliary","section") if capture["mode"] in ("both",role)},
                       "pages":page_results})
    return {"format":"picture-capture-visual-marker-evaluation-v1","project":capture["project"],
            "split":reference["split"],"tolerance_px":tolerance,"configurations":output,
            "warning":"No automatic threshold selection. Use development data only for tuning."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture",type=Path)
    parser.add_argument("reference",type=Path)
    parser.add_argument("--tolerance-px",type=float,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    result=evaluate(json.loads(args.capture.read_text(encoding="utf-8")),
                    json.loads(args.reference.read_text(encoding="utf-8")),tolerance=args.tolerance_px)
    with args.output.open("x",encoding="utf-8") as stream:
        json.dump(result,stream,ensure_ascii=False,allow_nan=False,indent=2)


if __name__=="__main__":
    main()
