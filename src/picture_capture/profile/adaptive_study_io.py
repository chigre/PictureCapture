"""Create-only study exports and immutable project-local review versions."""
from __future__ import annotations

import csv
from html import escape
import io
import json
import os
from pathlib import Path
import tempfile
import zipfile

from ..persistence.project_storage import profile_path
from .adaptive_bundle import MAX_BYTES, canonical_bytes, create_bundle, read_bundle

MAX_VERSIONS=256


def _publish(path,writer):
    """Stage on the destination filesystem, fsync, then link without overwrite."""
    path=Path(path)
    temp=None
    try:
        with tempfile.NamedTemporaryFile("w+b",dir=path.parent,prefix=".adaptive-version-",delete=False) as stream:
            temp=Path(stream.name)
            writer(stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp,path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def export_learning_study(path,study):
    if study.get("format")!="picture-capture-adaptive-live-study-v1" or study.get("publication_authorized") is not False:
        raise ValueError("invalid live study")
    bundle=study["recommended_bundle"]
    if bundle is not None:
        if not study["complete"] or bundle!=create_bundle(bundle["models"]):
            raise ValueError("invalid recommendation")
    rows=[]
    for attempt in study["calibration_attempts"]:
        for row in attempt["rows"]:
            rows.append(dict(stage="calibration",bundle=attempt["bundle"]["sha256"],**row))
    for row in study["holdout_pages"]:
        rows.append(dict(stage="holdout",bundle=study["frozen_bundle"]["sha256"],**row))
    csv_buffer=io.StringIO(newline="")
    fields=["stage","bundle","index","page","image_sha256","pdic_sha256","tp","fp","fn","unresolved","ambiguous","partial"]
    writer=csv.DictWriter(csv_buffer,fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    h=["<!doctype html><html lang='zh-Hans'><meta charset='utf-8'>",
       "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">",
       "<title>智能Profile学习报告</title><h1>智能Profile学习报告</h1>",
       "<p>仅建议审核模型，不启用画线。指标为与用户确认的保存PDIC的一致性。</p>",
       f"<p>完成：{study['complete']}；推荐模型：{bundle is not None}</p>",
       f"<p>原因：{escape(str(study.get('reason') or study.get('error') or '—'))}</p>",
       "<p>分组源页索引为从0开始；even对应第1、3、5…页。缺少某一种奇偶页时，不能外推到该页型。</p>",
       f"<p>各组源页索引奇偶分布：{escape(json.dumps(study.get('split_source_parity',{}),ensure_ascii=False))}</p>",
       f"<p>逐页最低一致性门槛：{escape(json.dumps(study.get('minimum_page_agreement',{}),ensure_ascii=False))}</p>",
       "<h2>图像版式探索（非生产分流规则）</h2>"]
    layout=study.get("layout_evidence")
    if layout:
        summary={key:layout[key] for key in (
            "distance_threshold","discovery_groups","assignments",
            "calibration_covered","holdout_covered","frozen_mixed_layout") if key in layout}
        h.append("<p>仅使用学习页建立分组；校准及留出页不参与重新聚类。混合候选始终在全部验证页评价。</p>")
        h.append(f"<pre>{escape(json.dumps(summary,ensure_ascii=False,indent=2))}</pre>")
    else:
        h.append("<p>无版式探索证据。</p>")
    h.extend(["<h2>学习及校准</h2><table border='1' cellpadding='4'>",
              "<tr><th>模型</th><th>校准摘要</th></tr>"])
    for attempt in study["calibration_attempts"]:
        names=", ".join(m["kind"] for m in attempt["bundle"]["models"])
        if attempt.get("mixed_layout"):
            names="混合版式候选："+names
        h.append(f"<tr><td>{escape(names)}</td><td>{escape(json.dumps(attempt.get('summary',{}),ensure_ascii=False))}</td></tr>")
    h.extend(["</table><h2>冻结模型留出页</h2>",
              f"<pre>{escape(json.dumps(study['holdout_summary'],ensure_ascii=False,indent=2))}</pre>",
              "<table border='1' cellpadding='4'><tr>",
              *[f"<th>{escape(f)}</th>" for f in fields],"</tr>"])
    for row in rows:
        h.extend(["<tr>",*[f"<td>{escape(str(row[f]))}</td>" for f in fields],"</tr>"])
    h.append("</table></html>")
    def write(stream):
        with zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("study.json",json.dumps(study,ensure_ascii=False,indent=2,allow_nan=False))
            archive.writestr("per_page.csv",csv_buffer.getvalue().encode("utf-8-sig"))
            archive.writestr("index.html","".join(h))
            if bundle is not None:
                archive.writestr("recommended_bundle.json",canonical_bytes(bundle))
    _publish(path,write)


def version_directory(project_root):
    return profile_path(Path(project_root)).with_name("adaptive_review_versions")


def _read_version(path):
    if path.is_symlink():
        raise ValueError("symlink version is not supported")
    with path.open("rb") as stream:
        bundle=read_bundle(stream.read(MAX_BYTES+1))
    if path.name!=bundle["sha256"]+".json":
        raise ValueError("version filename does not match content identity")
    return bundle


def save_review_version(project_root,bundle):
    """Explicitly save a candidate. No active pointer or settings mutation."""
    checked=create_bundle(bundle["models"])
    if checked!=bundle:
        raise ValueError("invalid bundle identity")
    root=version_directory(project_root)
    root.mkdir(parents=True,exist_ok=True)
    if root.is_symlink():
        raise ValueError("symlink version directory is not supported")
    path=root/(bundle["sha256"]+".json")
    data=canonical_bytes(bundle)
    if len(data)>MAX_BYTES:
        raise ValueError("bundle exceeds version size limit")
    if path.exists() or path.is_symlink():
        if _read_version(path)!=bundle:
            raise ValueError("existing immutable version differs")
        return path
    if sum(1 for _ in root.glob("*.json"))>=MAX_VERSIONS:
        raise ValueError("version library limit reached; export old versions separately")
    try:
        _publish(path,lambda stream:stream.write(data))
    except FileExistsError:
        if _read_version(path)!=bundle:
            raise
    return path


def list_review_versions(project_root):
    root=version_directory(project_root)
    if root.is_symlink():
        raise ValueError("symlink version directory is not supported")
    if not root.exists():
        return []
    paths=sorted(root.glob("*.json"),key=lambda p:p.name)
    if len(paths)>MAX_VERSIONS:
        raise ValueError("version library exceeds scan limit")
    versions=[]
    for path in paths:
        try:
            bundle=_read_version(path)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            versions.append({"name":path.name,"status":"error","error":str(exc)})
        else:
            versions.append({"name":path.name,"status":"ok","bundle":bundle})
    return versions
