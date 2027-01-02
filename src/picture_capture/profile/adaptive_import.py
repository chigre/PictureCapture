"""Import internally consistent learning reports as disabled review models.

Reports are untrusted user inputs. Recompute reported counts where available,
check split separation and payload consistency. This does NOT authenticate the
archive, independently reproduce learning or establish semantic accuracy.
"""
from __future__ import annotations

import hashlib
import math
import re

from .adaptive_bundle import (
    FORMAT, create_bundle, make_model, read_bundle, strict_json, validate_review_rule,
)
from .adaptive_row_features import FEATURE_NAMES, score_veto

MAX_REPORT_BYTES=32*1024*1024
_SHA=re.compile(r"[0-9a-f]{64}")
PAIR_FORMAT="picture-capture-adaptive-profile-study-v1"
SINGLE_FORMAT="picture-capture-adaptive-single-study-v1"
ROW_FORMAT="picture-capture-adaptive-row-rule-study-v1"


def _sha(value):
    if not isinstance(value,str) or not _SHA.fullmatch(value):
        raise ValueError("missing or invalid image/archive digest")
    return value


def _splits(report):
    groups=[report[k] for k in ("discovery","calibration","holdout")]
    if any(not isinstance(g,list) or not g or any(type(i) is not int or i<0 for i in g)
           for g in groups):
        raise ValueError("invalid page split")
    flattened=[i for g in groups for i in g]
    if len(flattened)!=len(set(flattened)) or sorted(flattened)!=list(range(len(flattened))):
        raise ValueError("overlapping or incomplete page split")
    return groups


def _count_rows(rows,expected):
    if not isinstance(rows,list) or len(rows)!=expected:
        raise ValueError("incomplete page evidence")
    hashes={};names=set()
    keys=("tp","fp","fn","safe","unresolved","excluded")
    totals={k:0 for k in keys}
    for row in rows:
        name=row["page"];sha=_sha(row["image_sha256"])
        if not isinstance(name,str) or not name or name in names or sha in hashes.values():
            raise ValueError("duplicate or invalid evaluated page")
        names.add(name);hashes[name]=sha
        for key in keys:
            value=row[key]
            if type(value) is not int or value<0:
                raise ValueError("invalid evaluation count")
            totals[key]+=value
        if row["safe"]+row["unresolved"]!=row["tp"]+row["fp"]:
            raise ValueError("safe/unresolved count does not match candidates")
    tp,fp,fn=(totals[k] for k in ("tp","fp","fn"))
    return dict(totals,pages=expected,f1=2*tp/max(1,2*tp+fp+fn)),hashes


def _summary_equal(actual,claimed):
    if not isinstance(claimed,dict) or set(claimed)!=set(actual):
        raise ValueError("incomplete summary")
    if any(type(claimed[k]) not in (int,float) or not math.isclose(
            claimed[k],v,rel_tol=1e-9,abs_tol=1e-9) for k,v in actual.items()):
        raise ValueError("summary inconsistent with page evidence")


def _anchor_model(report,raw,kind):
    if report.get("complete") is not True or report["learning"].get("status")!="candidate":
        raise ValueError("learning did not produce a completed candidate")
    _,cal,holdout=_splits(report)
    attempts=report["calibration_attempts"]
    if not isinstance(attempts,list) or len(attempts)!=3 or {a["threshold"] for a in attempts}!={.72,.76,.80}:
        raise ValueError("missing calibration alternatives")
    previous=None
    for attempt in attempts:
        actual,hashes=_count_rows(attempt["pages"],len(cal))
        _summary_equal(actual,attempt["summary"])
        if previous is not None and previous!=hashes:
            raise ValueError("calibration alternatives use different pages")
        previous=hashes
    selected=min(attempts,key=lambda a:(a["summary"]["fp"]+a["summary"]["fn"],
                                         a["summary"]["unresolved"],abs(a["threshold"]-.76)))
    frozen=report["frozen_config"] if kind=="attribute_pair" else report["frozen_profile"]
    initial=report["learning"]["config"] if kind=="attribute_pair" else report["learning"]["profile"]
    if frozen["threshold"]!=selected["threshold"]:
        raise ValueError("frozen threshold differs from calibration choice")
    expected=dict(initial,threshold=selected["threshold"])
    if kind=="attribute_pair":
        # Tall-head recovery is an explicit experiment-level option in V1.
        expected["tall_head_recovery"]=frozen.get("tall_head_recovery",False)
        if "tall_head_recovery" not in frozen:
            expected.pop("tall_head_recovery")
    if frozen!=expected:
        raise ValueError("frozen payload differs from discovered model")
    stats,hashes=_count_rows(report["holdout_pages"],len(holdout))
    _summary_equal(stats,report["holdout_summary"])
    if set(hashes)&set(previous) or set(hashes.values())&set(previous.values()):
        raise ValueError("holdout overlaps calibration")
    if stats["tp"]+stats["fn"]==0:
        raise ValueError("no labelled reference evidence")
    return make_model(kind,frozen,origin={
        "report_sha256":hashlib.sha256(raw).hexdigest(),
        "archive_sha256":_sha(report["archive_sha256"]),"evaluation":stats,
        "reference_semantics":"Imported report: internally checked saved-PDIC agreement; not independently reproduced.",
    })


def _row_model(report,raw):
    if report.get("status")!="candidate" or report.get("advisory_only") is not True:
        raise ValueError("no advisory row model available")
    rule=validate_review_rule(report["rule"])
    rows=report["all_rows"]
    if not isinstance(rows,list) or not rows or len(rows)>100000:
        raise ValueError("invalid row evidence")
    names={};indices={};hashes={};keys=set();groups=[[],[],[]]
    for row in rows:
        name,index,sha=row["page"],row["page_index"],_sha(row["image_sha256"])
        if (not isinstance(name,str) or not name or type(index) is not int or index<0
                or names.setdefault(name,index)!=index or indices.setdefault(index,name)!=name
                or hashes.setdefault(sha,name)!=name
                or type(row["matched_reference"]) is not bool):
            raise ValueError("invalid or duplicate page evidence")
        xy=row["source_xy"]
        if not isinstance(xy,list) or len(xy)!=2 or any(type(x) is not int or x<0 for x in xy):
            raise ValueError("invalid row coordinate")
        key=(name,*xy)
        if key in keys:
            raise ValueError("duplicate marker evidence")
        keys.add(key)
        f=row["features"]
        if f is not None and (not isinstance(f,dict) or set(f)!=set(FEATURE_NAMES)
                or any(type(v) not in (int,float) or not math.isfinite(v) for v in f.values())):
            raise ValueError("invalid visual evidence")
        groups[0 if index%4<2 else index%4-1].append(row)
    for group,key in zip(groups,("discovery","calibration","holdout")):
        if not group:
            raise ValueError("missing evaluation split")
        _summary_equal(score_veto(group,rule),report[key])
    if (report["discovery"]["lost_reference"] or report["calibration"]["lost_reference"]):
        raise ValueError("rule violates conservative fit requirement")
    split_counts=[len({r["page"] for r in g}) for g in groups]
    if split_counts!=report["split_counts"]:
        raise ValueError("split page counts inconsistent")
    return make_model("row_review",{"rule":rule},origin={
        "report_sha256":hashlib.sha256(raw).hexdigest(),
        "archive_sha256":_sha(report["archive_sha256"]),
        "evaluation":dict(report["holdout"],pages=split_counts[2]),
        "reference_semantics":"Historical automatic candidates vs saved PDIC; advisory only, not fresh detector performance.",
    })


def import_models(raw):
    value=strict_json(raw,limit=MAX_REPORT_BYTES)
    if not isinstance(value,dict):
        raise ValueError("adaptive input must be an object")
    fmt=value.get("format")
    if fmt==FORMAT:
        return read_bundle(raw)["models"]
    if fmt in (PAIR_FORMAT,SINGLE_FORMAT):
        return [_anchor_model(value,raw,"attribute_pair" if fmt==PAIR_FORMAT else "single_anchor")]
    if fmt==ROW_FORMAT:
        return [_row_model(value,raw)]
    if value.get("enabled") is False and "profile" in value:
        return [make_model("attribute_pair",value,origin={
            "report_sha256":hashlib.sha256(raw).hexdigest(),
            "reference_semantics":"Unvalidated disabled configuration; review only.",
        })]
    raise ValueError("unsupported learning report or non-disabled configuration")


def merge_imports(raw_files):
    models={}
    for raw in raw_files:
        for model in import_models(raw):
            existing=models.get(model["id"])
            if existing is not None and existing!=model:
                raise ValueError("same model with different provenance; choose one record")
            models[model["id"]]=model
    return create_bundle(models.values())
