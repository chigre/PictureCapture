"""Read-only paired-attribute audit against existing ordinary annotations.

A disagreement is NOT a deletion, a missed true head, or an authorization to
write. Existing manually subdivided entries remain first-class observations.
"""
from __future__ import annotations

import csv
import hashlib
from html import escape
import io
import json
from pathlib import Path
from time import perf_counter
import zipfile

from PIL import Image

from ..io.formats import parse_pdic_bytes, pdic_path
from ..preprocess.analysis_image import normalize_page_rgb
from ..quality.ordered_marker_matching import match_ordered_markers
from .attribute_pair_workflow import page_input_revision, propose_attribute_pair_entries


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _pdic_bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return None


def compare_attribute_proposals(report, existing, *, tolerance):
    """Align all nonexcluded proposals, including unresolved separator sites."""
    if not isinstance(tolerance,int) or isinstance(tolerance,bool) or tolerance<0:
        raise ValueError("invalid comparison tolerance")
    starts,widths=report["starts"],report["widths"]
    if not starts or len(starts)!=len(widths):
        raise ValueError("invalid comparison geometry")
    old=[]
    for index,entry in enumerate(existing):
        x,y=int(entry.x),int(entry.y)
        lane=min(range(len(starts)),key=lambda i:abs(x-starts[i]))
        if abs(x-starts[lane])>max(12,.10*widths[lane]):
            lane=None
        old.append(dict(index=index,x=x,y=y,column=lane,word=str(entry.word or "")))
    excluded={(r["hit"]["column"],r["hit"]["y"]) for r in report["excluded"]}
    unresolved={(r["hit"]["column"],r["hit"]["y"]) for r in report["review"]}
    new=[]
    for row in report["proposals"]:
        h=row["hit"]
        key=h["column"],h["y"]
        if key in excluded:
            continue
        y=row["separator_y"]
        review=y is None or key in unresolved
        new.append(dict(row,comparison_y=h["y"] if review else y,review_required=review))
    old_order=sorted(range(len(old)),key=lambda i:(old[i]["column"] is None,
                    old[i]["column"] or 0,old[i]["y"],old[i]["index"]))
    new_order=sorted(range(len(new)),key=lambda i:(new[i]["hit"]["column"],new[i]["comparison_y"],i))
    edges=[]
    for a,i in enumerate(new_order):
        for b,j in enumerate(old_order):
            n,o=new[i],old[j]
            if n["hit"]["column"]!=o["column"]:
                continue
            delta=abs(n["comparison_y"]-o["y"])
            if delta<=tolerance:
                edges.append((delta,a,b))
    pairs=[(new_order[a],old_order[b]) for a,b in match_ordered_markers(
        len(new_order),len(old_order),edges)]
    used_new={a for a,b in pairs};used_old={b for a,b in pairs}
    matched=[dict(proposal=new[a],existing=old[b],
                  delta_y=new[a]["comparison_y"]-old[b]["y"]) for a,b in pairs]
    return {"tolerance_px":tolerance,"matched":matched,
            "new_candidates":[n for i,n in enumerate(new) if i not in used_new],
            "existing_only_preserve":[o for i,o in enumerate(old) if i not in used_old],
            "review_required":[n for n in new if n["review_required"]],
            "excluded":report["excluded"]}


def audit_attribute_page(page, settings, config, *, core, page_index):
    """Read scan, current PDIC and live geometry, verify snapshots, never write."""
    page=Path(page)
    start=perf_counter()
    before=page_input_revision(page)
    path=pdic_path(page)
    pdic_raw=_pdic_bytes(path)
    raw=page.read_bytes()
    with Image.open(io.BytesIO(raw)) as opened:
        image=normalize_page_rgb(opened)
    try:
        effective=core.effective_page_settings(settings,image.size,page_index)
        entries,_,report=propose_attribute_pair_entries(
            image,settings,config,core=core,page_index=page_index,
            sections=core.read_page_sections(page))
        reference=parse_pdic_bytes(path,pdic_raw) if pdic_raw is not None else []
        tolerance=max(8,round(float(effective.character_height)*.5))
        comparison=compare_attribute_proposals(report,reference,tolerance=tolerance)
        size=list(image.size)
    finally:
        image.close()
    if page_input_revision(page)!=before or pdic_path(page)!=path or _pdic_bytes(path)!=pdic_raw:
        raise RuntimeError("原图、Section或已有PDIC在核对期间改变，本页结果无效")
    return {"status":"ok","index":page_index,"page":page.name,
            "image_sha256":_sha(raw),"source_size":size,
            "pdic_sha256":_sha(pdic_raw) if pdic_raw is not None else None,
            "reference_present":pdic_raw is not None,"existing_count":len(reference),
            "safe_count":len(entries),"geometry":{"starts":report["starts"],"widths":report["widths"]},
            "comparison":comparison,"wall_ms":round((perf_counter()-start)*1000,2)}


def audit_summary(row):
    comp=row.get("comparison",{})
    return {"page":row["page"],"status":row["status"],
            "existing":row.get("existing_count"),"safe":row.get("safe_count"),
            "matched":len(comp.get("matched",[])) if comp else None,
            "new_candidates":len(comp.get("new_candidates",[])) if comp else None,
            "existing_only_preserve":len(comp.get("existing_only_preserve",[])) if comp else None,
            "review_required":len(comp.get("review_required",[])) if comp else None,
            "excluded":len(comp.get("excluded",[])) if comp else None,
            "error":row.get("error","")}


def write_attribute_audit(path, rows, *, requested, config, stopped=False, batch_error=None):
    """Exclusive, standalone report; no project or source-image modifications."""
    rows=list(rows)
    summaries=[audit_summary(row) for row in rows]
    complete=(not stopped and not batch_error and len(rows)==requested
              and all(r["status"]=="ok" for r in rows))
    report={"format":"picture-capture-attribute-pair-audit-v1","requested":requested,
            "complete":complete,"stopped":bool(stopped),"batch_error":str(batch_error) if batch_error else None,
            "config":config,"pages":rows,
            "warning":"Only agreement with existing annotations, not an accuracy estimate. Preserve existing-only lines."}
    fields=list(audit_summary({"page":"","status":""}))
    csv_text=io.StringIO(newline="")
    writer=csv.DictWriter(csv_text,fieldnames=fields)
    writer.writeheader()
    writer.writerows(summaries)
    html=["<!doctype html><html lang='zh-Hans'><meta charset='utf-8'>",
          "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">",
          "<title>双图案词条只读核对</title><h1>双图案词条只读核对</h1>",
          f"<p>完成 {len(rows)}/{requested} 页；完整={complete}。原有独立标注必须保留；未匹配不等于错误。</p>",
          "<table border='1' cellpadding='4'><tr>",
          *[f"<th>{escape(f)}</th>" for f in fields],"</tr>"]
    for summary in summaries:
        html.extend(["<tr>",*[f"<td>{escape(str(summary[f]) if summary[f] is not None else '—')}</td>" for f in fields],"</tr>"])
    html.append("</table>")
    for row in rows:
        c=row.get("comparison")
        if not c:
            continue
        html.append(f"<h2>{escape(row['page'])}</h2><p>容差 {c['tolerance_px']} px</p>")
        for key,label in (("new_candidates","新增候选"),("existing_only_preserve","原有独立标注（保留）"),("review_required","待审核"),("excluded","模板/Section排除")):
            html.append(f"<details><summary>{label} {len(c[key])}</summary><pre>{escape(json.dumps(c[key],ensure_ascii=False,indent=2))}</pre></details>")
    html.append("</html>")
    path=Path(path)
    with zipfile.ZipFile(path,"x",compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("report.json",json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
        archive.writestr("per_page.csv",csv_text.getvalue().encode("utf-8-sig"))
        archive.writestr("index.html","".join(html))
    return complete
