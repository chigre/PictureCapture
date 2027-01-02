"""Snapshot-checked whole-project review and standalone atomic report."""
from __future__ import annotations

import csv
import hashlib
from html import escape
import io
import json
import os
from pathlib import Path
import tempfile
from time import perf_counter
import zipfile

from PIL import Image

from ..io.formats import parse_pdic_bytes,pdic_path
from ..ordinary.attribute_pair_workflow import page_input_revision
from ..ordinary.attribute_pair_audit import _pdic_bytes
from ..preprocess.analysis_image import normalize_page_rgb
from .adaptive_bundle import create_bundle
from .adaptive_review import review_adaptive_page


def audit_adaptive_page(page,settings,bundle,*,core,page_index):
    page=Path(page)
    start=perf_counter()
    revision=page_input_revision(page)
    path=pdic_path(page)
    pdic_raw=_pdic_bytes(path)
    raw=page.read_bytes()
    with Image.open(io.BytesIO(raw)) as opened:
        image=normalize_page_rgb(opened)
    try:
        existing=parse_pdic_bytes(path,pdic_raw) if pdic_raw is not None else []
        report=review_adaptive_page(image,settings,bundle,existing,core=core,
            page_index=page_index,sections=core.read_page_sections(page))
        size=list(image.size)
    finally:
        image.close()
    if page_input_revision(page)!=revision or pdic_path(page)!=path or _pdic_bytes(path)!=pdic_raw:
        raise RuntimeError("扫描图、Section或PDIC在核对期间改变，本页结果无效")
    return {"page":page.name,"index":page_index,
            "status":"ok" if report["complete"] else "partial",
            "source_size":size,"image_sha256":hashlib.sha256(raw).hexdigest(),
            "pdic_sha256":hashlib.sha256(pdic_raw).hexdigest() if pdic_raw is not None else None,
            "reference_present":pdic_raw is not None,"existing_count":len(existing),
            "review":report,"wall_ms":round((perf_counter()-start)*1000,2)}


def summary(row):
    review=row.get("review")
    comp=review["comparison"] if review else {}
    groups=review["groups"] if review else []
    return {"page":row["page"],"status":row["status"],
            "existing":row.get("existing_count"),
            "matched":len(comp["matched"]) if review else None,
            "new_candidates":len(comp["new_candidates"]) if review else None,
            "existing_only_preserve":len(comp["existing_only_preserve"]) if review else None,
            "ambiguous_groups":sum(g["status"]=="ambiguous" for g in groups) if review else None,
            "row_review_flags":len({r["existing_index"] for r in review["row_flags"]}) if review else None,
            "comparison_partial":review["comparison_is_partial"] if review else None,
            "error":row.get("error","")}


def write_adaptive_review(path,rows,*,requested,bundle,stopped=False,batch_error=None):
    """Publish only an entire ZIP via create-only link. Never overwrite."""
    checked=create_bundle(bundle["models"])
    if checked!=bundle:
        raise ValueError("adaptive bundle identity mismatch")
    rows=list(rows)
    if type(requested) is not int or requested<1 or len(rows)>requested:
        raise ValueError("invalid requested page count")
    if len({r["index"] for r in rows})!=len(rows) or any(
            type(r["index"]) is not int or not 0<=r["index"]<requested for r in rows):
        raise ValueError("invalid or duplicated page index")
    for row in rows:
        if "review" in row and row["review"]["bundle_sha256"]!=checked["sha256"]:
            raise ValueError("page review used a different bundle")
    complete=(not stopped and not batch_error and len(rows)==requested
              and all(r["status"]=="ok" for r in rows))
    report={"format":"picture-capture-adaptive-project-review-v1",
            "requested":requested,"complete":complete,"stopped":bool(stopped),
            "batch_error":str(batch_error) if batch_error else None,
            "bundle":checked,"pages":rows,
            "warning":"Review only. Existing annotations and manual subdivisions are preserved. "
                      "Agreement with saved PDIC is not semantic accuracy."}
    fields=list(summary({"page":"","status":""}))
    csv_out=io.StringIO(newline="")
    writer=csv.DictWriter(csv_out,fieldnames=fields)
    writer.writeheader()
    html=["<!doctype html><html lang='zh-Hans'><meta charset='utf-8'>",
          "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">",
          "<title>Adaptive Profile 只读核对</title><h1>Adaptive Profile 只读核对</h1>",
          f"<p>已记录 {len(rows)}/{requested} 页；完整={complete}。原线保留；未匹配不等于错误。</p>",
          "<table border='1' cellpadding='4'><tr>",
          *[f"<th>{escape(f)}</th>" for f in fields],"</tr>"]
    for row in rows:
        s=summary(row)
        writer.writerow(s)
        html.extend(["<tr>",*[f"<td>{escape(str(s[f]) if s[f] is not None else '—')}</td>"
                             for f in fields],"</tr>"])
    html.append("</table>")
    for row in rows:
        review=row.get("review")
        if review is None:
            continue
        html.append(f"<h2>{escape(row['page'])}</h2>")
        sections={"模型状态":review["models"],"冲突组":[g for g in review["groups"] if g["status"]=="ambiguous"],
                  "新增候选":review["comparison"]["new_candidates"],
                  "独立原线（保留）":review["comparison"]["existing_only_preserve"],
                  "可疑原线（保留）":review["row_flags"]}
        for label,data in sections.items():
            html.append(f"<details><summary>{label} {len(data)}</summary><pre>"
                        f"{escape(json.dumps(data,ensure_ascii=False,indent=2))}</pre></details>")
    html.append("</html>")
    path=Path(path)
    temp=None
    try:
        with tempfile.NamedTemporaryFile("w+b",dir=path.parent,prefix=".adaptive-review-",delete=False) as out:
            temp=Path(out.name)
            with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("report.json",json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
                archive.writestr("per_page.csv",csv_out.getvalue().encode("utf-8-sig"))
                archive.writestr("index.html","".join(html))
            out.flush()
            os.fsync(out.fileno())
        os.link(temp,path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return complete
