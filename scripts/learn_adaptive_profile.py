#!/usr/bin/env python3
"""Learn and evaluate a disabled adaptive profile from a training-v3 ZIP.

Separate page indices for discovery/calibration/evaluation. Never activate a
profile, overwrite input files, or treat saved PDIC as semantic ground truth.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import zipfile

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from picture_capture.profile.adaptive_visual import anchor_patch, learn_attribute_pair
from picture_capture.ordinary.attribute_pair_workflow import propose_attribute_pair_entries
from picture_capture.ordinary.attribute_pair_audit import compare_attribute_proposals
from picture_capture.bootstrap.worker import build_worker_services
from picture_capture.models import AppSettings, Entry


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load_page(z, record, settings):
    annotation=json.loads(z.read(record["annotation"]))
    raw=z.read(record["image"])
    with Image.open(io.BytesIO(raw)) as opened:
        image=opened.convert("RGB")
    try:
        layout=annotation["layout"]
        if layout["transform_used_internally"]!="identity":
            raise ValueError("learning currently supports straight horizontal LTR lanes")
        paths=layout["source_column_paths_xy"]
        if any(not p or any(x!=p[0][0] for x,y in p) for p in paths):
            raise ValueError("curved or missing column paths")
        starts=[p[0][0] for p in paths]
        widths=[min(settings.column_width,image.width-x) for x in starts]
        if not starts or any(w<=0 or x<0 for x,w in zip(starts,widths)) or any(x+w>n for x,w,n in zip(starts,widths,starts[1:])):
            raise ValueError("invalid source lanes")
        rows=annotation["ground_truth_lines"]
        return image,annotation,starts,widths,rows,sha(raw)
    except BaseException:
        image.close()
        raise


def sample_windows(z,records,settings,indices):
    positive,negative=[],[]
    for index in indices:
        record=records[index]
        image,_,starts,widths,rows,_=load_page(z,record,settings)
        with image:
            def lane(row):
                return min(range(len(starts)),key=lambda c:abs(starts[c]-row["source_x"]))
            def patch(c,y):
                return anchor_patch(image,page=record["page"],lane=c,left=starts[c],width=widths[c],y=y)
            for row in rows[::max(1,len(rows)//8)][:8]:
                p=patch(lane(row),row["source_y"])
                if p is not None:
                    positive.append(p)
            for c in range(len(starts)):
                yy=sorted(r["source_y"] for r in rows if lane(r)==c)
                for a,b in zip(yy,yy[1:]):
                    if b-a>widths[c]*.34:
                        p=patch(c,(a+b)//2)
                        if p is not None:
                            negative.append(p)
    return positive[:64],negative[:64]


def evaluate_page(z,record,settings,index,config,core):
    image,annotation,_,_,rows,digest=load_page(z,record,settings)
    with image:
        entries,_,report=propose_attribute_pair_entries(image,settings,config,core=core,
                                                         page_index=annotation.get("page_index",index))
        effective=core.effective_page_settings(settings,image.size,annotation.get("page_index",index))
        existing=[Entry(word=r.get("word", ""),x=r["source_x"],y=r["source_y"]) for r in rows]
        comp=compare_attribute_proposals(report,existing,tolerance=max(8,round(effective.character_height*.5)))
    return {"page":record["page"],"image_sha256":digest,"tp":len(comp["matched"]),"fp":len(comp["new_candidates"]),
            "fn":len(comp["existing_only_preserve"]),"safe":len(entries),"unresolved":len(comp["review_required"]),
            "excluded":len(comp["excluded"]),"new_candidates":comp["new_candidates"],
            "existing_only_preserve":comp["existing_only_preserve"]}


def totals(rows):
    t={key:sum(r[key] for r in rows) for key in ("tp","fp","fn","safe","unresolved","excluded")}
    tp,fp,fn=t["tp"],t["fp"],t["fn"]
    t["f1"]=2*tp/max(1,2*tp+fp+fn)
    t["pages"]=len(rows)
    return t


def run(archive,output,discovery,calibration,*,tall_head_recovery=False):
    if output.exists():
        raise FileExistsError(output)
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory() as temp:
        manifest=json.loads(z.read("dataset_manifest.json"))
        if manifest["format"]!="picture-capture-training-v3":
            raise ValueError("requires training-v3 archive")
        records=manifest["page_records"]
        if len({r["page"] for r in records})!=len(records):
            raise ValueError("duplicate page names")
        if not (2<=len(discovery)<=8 and len(calibration)>=2):
            raise ValueError("need 2–8 discovery pages and at least 2 calibration pages")
        if len(set(discovery+calibration))!=len(discovery+calibration) or any(not 0<=i<len(records) for i in discovery+calibration):
            raise ValueError("invalid or overlapping page splits")
        holdout=[i for i in range(len(records)) if i not in discovery+calibration]
        if not holdout:
            raise ValueError("holdout pages required")
        hashes=[sha(z.read(r["image"])) for r in records]
        if len(set(hashes))!=len(hashes):
            raise ValueError("duplicate image pixels/bytes; remove duplicate pages before splitting")
        settings_path=Path(temp)/"settings.json"
        settings_path.write_text(json.dumps(manifest["settings"]),encoding="utf-8")
        settings=AppSettings.from_json(settings_path)
        if (settings.layout_transform!="identity" or settings.layout_columns_policy!="fixed"
                or settings.layout_writing_mode!="horizontal-tb" or settings.layout_text_direction!="ltr"
                or settings.follow_column_deformation or settings.layout_mask_illustrations):
            raise ValueError("unsupported learning geometry; retain current Profile")
        positives,negatives=sample_windows(z,records,settings,discovery)
        result=learn_attribute_pair(positives,negatives)
        report={"format":"picture-capture-adaptive-profile-study-v1","archive_sha256":sha(archive.read_bytes()),
                "project":manifest.get("project_name"),"discovery":discovery,"calibration":calibration,
                "holdout":holdout,"learning":result,"complete":False,
                "negative_semantics":"midpoints of long saved-entry intervals; proxy controls",
                "reference_semantics":"agreement with saved PDIC, not independent semantic headword truth"}
        if result["status"]=="candidate":
            core=build_worker_services().processing._core
            config=dict(result["config"],tall_head_recovery=bool(tall_head_recovery))
            attempts=[]
            for threshold in (.72,.76,.80):
                cfg=dict(config,threshold=threshold)
                rows=[evaluate_page(z,records[i],settings,i,cfg,core) for i in calibration]
                attempts.append({"threshold":threshold,"summary":totals(rows),"pages":rows})
            selected=min(attempts,key=lambda a:(a["summary"]["fp"]+a["summary"]["fn"],a["summary"]["unresolved"],abs(a["threshold"]-.76)))
            frozen=dict(config,threshold=selected["threshold"])
            report.update(calibration_attempts=attempts,frozen_config=frozen)
            rows=[]
            for i in holdout:
                rows.append(evaluate_page(z,records[i],settings,i,frozen,core))
                print(records[i]["page"],len(rows),len(holdout),flush=True)
            report.update(holdout_pages=rows,holdout_summary=totals(rows),complete=True)
        with output.open("x",encoding="utf-8") as stream:
            json.dump(report,stream,ensure_ascii=False,indent=2,allow_nan=False)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--discovery",type=int,nargs="+",required=True,help="zero-based page indices")
    p.add_argument("--calibration",type=int,nargs="+",required=True,help="zero-based page indices")
    p.add_argument("--tall-head-recovery",action="store_true")
    a=p.parse_args()
    result=run(a.archive,a.output,a.discovery,a.calibration,tall_head_recovery=a.tall_head_recovery)
    print(json.dumps(result.get("holdout_summary",result["learning"]),ensure_ascii=False))
