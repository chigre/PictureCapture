#!/usr/bin/env python3
"""Study a learned single entry-prefix anchor on training-v3 pages.

Learn from saved starts and proxy body rows, calibrate on disjoint pages,
then score frozen coarse proposals. No separator certification or PDIC writes.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile

import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from learn_adaptive_profile import load_page,sha,totals
from picture_capture.bootstrap.worker import build_worker_services
from picture_capture.models import AppSettings,Entry
from picture_capture.ordinary.attribute_pair_audit import compare_attribute_proposals
from picture_capture.ordinary.attribute_pair_workflow import attribute_pair_geometry
from picture_capture.ordinary.compound_heads import _ink_runs
from picture_capture.profile.adaptive_visual import anchor_patch
from picture_capture.profile.adaptive_single_anchor import learn_single_anchor,match_single_anchor
from picture_capture.profile.adaptive_import import SINGLE_FORMAT


def proxy_body_rows(image,*,left,width,anchors,reference):
    """Sample ink-bearing rows far from labelled starts, not blank midpoints.

    These are provisional negatives, never proof of a true body role.
    """
    if not 8<=reference<=image.height or not 0<=left<left+width<=image.width:
        return []
    margin=max(2,round(reference*.10))
    if width<=2*margin:
        return []
    with image.crop((left+margin,0,left+width-margin,image.height)) as crop,crop.convert("L") as gray:
        counts=np.count_nonzero(np.asarray(gray)<170,axis=1)
    runs=_ink_runs(counts>=max(3,round(reference*.10)),max(1,round(reference*.10)))
    starts=[]
    for a,b in runs:
        if not .22*reference<=b-a<=1.5*reference:
            continue
        y=max(0,a-round(reference*.10))
        if any(abs(y-v)<reference*.9 for v in anchors):
            continue
        starts.append(y)
    return starts


def _verified(annotation):
    if annotation.get("annotation_status")!="human_verified_saved_pdic":
        raise ValueError("human-verified saved PDIC required")


def sample_windows(z,records,settings,indices):
    positive,negative=[],[]
    for index in indices:
        record=records[index]
        image,annotation,starts,widths,rows,_=load_page(z,record,settings)
        with image:
            _verified(annotation)
            ref=float(annotation["layout"]["line_height_px"])
            lanes=[[] for _ in starts]
            for row in rows:
                c=min(range(len(starts)),key=lambda i:abs(row["source_x"]-starts[i]))
                if abs(row["source_x"]-starts[c])<=max(12,.10*widths[c]):
                    lanes[c].append(int(row["source_y"]))
            positives=[(c,y) for c,ys in enumerate(lanes) for y in sorted(set(ys))]
            negatives=[(c,y) for c,(x,w) in enumerate(zip(starts,widths))
                       for y in proxy_body_rows(image,left=x,width=w,anchors=lanes[c],reference=ref)]
            for pool,target in ((positives,positive),(negatives,negative)):
                # Every chosen page has the same bounded contribution.
                for c,y in pool[::max(1,len(pool)//8)][:8]:
                    patch=anchor_patch(image,page=record["page"],lane=c,left=starts[c],
                                       width=widths[c],y=y)
                    if patch is not None:
                        target.append(patch)
    return positive[:64],negative[:64]


def evaluate(z,record,settings,index,profile,core):
    image,annotation,_,_,rows,digest=load_page(z,record,settings)
    with image:
        _verified(annotation)
        page_index=annotation.get("page_index",index)
        effective,geo,starts,widths=attribute_pair_geometry(image,settings,core=core,page_index=page_index)
        hits=match_single_anchor(image,[int(x) for x in starts],[int(w) for w in widths],profile,
                                 top=int(geo.top),bottom=int(geo.bottom))
        proposals=[];excluded=[]
        for h in hits:
            row={"hit":asdict(h),"separator_y":None}
            target=proposals if core.entry_allowed_by_page_template(
                h.x,h.y,image.size,effective,page_index) else excluded
            target.append(row)
        report={"starts":starts,"widths":widths,"proposals":proposals,
                "excluded":excluded,"review":proposals}
        existing=[Entry(word=r.get("word",""),x=r["source_x"],y=r["source_y"]) for r in rows]
        comp=compare_attribute_proposals(report,existing,tolerance=max(8,round(effective.character_height*.5)))
    return {"page":record["page"],"image_sha256":digest,"tp":len(comp["matched"]),
            "fp":len(comp["new_candidates"]),"fn":len(comp["existing_only_preserve"]),
            "safe":0,"unresolved":len(proposals),"excluded":len(excluded),
            "new_candidates":comp["new_candidates"],"existing_only_preserve":comp["existing_only_preserve"]}


def run(archive,output,discovery,calibration):
    if output.exists():
        raise FileExistsError(output)
    with zipfile.ZipFile(archive) as z,tempfile.TemporaryDirectory() as temp:
        manifest=json.loads(z.read("dataset_manifest.json"))
        if manifest["format"]!="picture-capture-training-v3":
            raise ValueError("requires training-v3 archive")
        records=manifest["page_records"]
        if len({r["page"] for r in records})!=len(records):
            raise ValueError("duplicate page names")
        if not (2<=len(discovery)<=8 and len(calibration)>=2):
            raise ValueError("need 2–8 discovery and at least two calibration pages")
        indices=discovery+calibration
        if len(set(indices))!=len(indices) or any(not 0<=i<len(records) for i in indices):
            raise ValueError("overlapping or invalid splits")
        holdout=[i for i in range(len(records)) if i not in indices]
        if not holdout:
            raise ValueError("holdout pages required")
        hashes=[sha(z.read(r["image"])) for r in records]
        if len(set(hashes))!=len(hashes):
            raise ValueError("duplicate image bytes across pages")
        settings_path=Path(temp)/"settings.json"
        settings_path.write_text(json.dumps(manifest["settings"]),encoding="utf-8")
        settings=AppSettings.from_json(settings_path)
        if (settings.layout_transform!="identity" or settings.layout_columns_policy!="fixed"
                or settings.layout_writing_mode!="horizontal-tb" or settings.layout_text_direction!="ltr"
                or settings.follow_column_deformation or settings.layout_mask_illustrations):
            raise ValueError("unsupported visual-anchor geometry; retain current Profile")
        pos,neg=sample_windows(z,records,settings,discovery)
        if len(pos)<12 or len(neg)<8 or any(len({p.page for p in group})<2 for group in (pos,neg)):
            learned={"status":"abstain","reason":"insufficient label windows","profile":None,
                     "positive_windows":len(pos),"comparison_windows":len(neg)}
        else:
            learned=learn_single_anchor(pos,neg)
        with archive.open("rb") as stream:
            archive_hash=hashlib.file_digest(stream,"sha256").hexdigest()
        report={"format":SINGLE_FORMAT,"archive_sha256":archive_hash,
                "discovery":discovery,"calibration":calibration,"holdout":holdout,
                "learning":learned,"complete":False,
                "negative_semantics":"ink-bearing rows away from saved anchors; proxy controls",
                "reference_semantics":"coarse candidate agreement with saved PDIC; no archived Section replay"}
        if learned["status"]=="candidate":
            core=build_worker_services().processing._core
            attempts=[]
            for threshold in (.72,.76,.80):
                profile=dict(learned["profile"],threshold=threshold)
                rows=[evaluate(z,records[i],settings,i,profile,core) for i in calibration]
                attempts.append({"threshold":threshold,"summary":totals(rows),"pages":rows})
            choice=min(attempts,key=lambda a:(a["summary"]["fp"]+a["summary"]["fn"],
                       a["summary"]["unresolved"],abs(a["threshold"]-.76)))
            frozen=dict(learned["profile"],threshold=choice["threshold"])
            rows=[]
            for i in holdout:
                rows.append(evaluate(z,records[i],settings,i,frozen,core))
                print(records[i]["page"],len(rows),len(holdout),flush=True)
            report.update(calibration_attempts=attempts,frozen_profile=frozen,
                          holdout_pages=rows,holdout_summary=totals(rows),complete=True)
        with output.open("x",encoding="utf-8") as stream:
            json.dump(report,stream,ensure_ascii=False,indent=2,allow_nan=False)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path);parser.add_argument("output",type=Path)
    parser.add_argument("--discovery",nargs="+",type=int,required=True)
    parser.add_argument("--calibration",nargs="+",type=int,required=True)
    args=parser.parse_args()
    result=run(args.archive,args.output,args.discovery,args.calibration)
    print(result.get("holdout_summary",result["learning"]))
