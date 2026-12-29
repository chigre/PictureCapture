#!/usr/bin/env python3
"""Learn advisory visual veto rules from real training-v3 historical baselines.

Compare captured automatic markers with saved PDIC using the existing ordered
alignment. This is not a fresh detector run, and no learned rule is activated.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from audit_ordinary_training_v3 import ordered_alignment
from picture_capture.profile.adaptive_row_features import (
    learn_conservative_veto, row_witnesses, score_veto,
)


def capture_rows(z,manifest,start,end):
    """Read-only extraction from recorded, physical source coordinates."""
    output=[]
    for i in range(start,end):
        record=manifest["page_records"][i]
        annotation=json.loads(z.read(record["annotation"]))
        if annotation.get("annotation_status")!="human_verified_saved_pdic":
            raise ValueError("human-verified saved PDIC required")
        rows=annotation["ground_truth_lines"]
        snapshot=json.loads(z.read(f'artifacts/{Path(record["page"]).stem}_auto_baseline.json'))
        if snapshot["provenance"]!="captured_at_automatic_draw":
            raise ValueError("captured automatic baseline required")
        predictions=snapshot["entries"]
        layout=annotation["layout"]
        paths=layout["source_column_paths_xy"]
        if (layout["transform_used_internally"]!="identity" or not paths
                or any(not p or any(x!=p[0][0] for x,y in p) for p in paths)):
            raise ValueError("only straight horizontal source lanes supported")
        starts=[p[0][0] for p in paths]
        ref=layout["line_height_px"]
        tolerance=max(8,round(ref*.5))
        _,fp,_=ordered_alignment(predictions,rows,tolerance,starts)
        fp_coords={(q["source_x"],q["source_y"]) for q in fp}
        coords={(q["source_x"],q["source_y"]) for q in predictions}
        if len(coords)!=len(predictions):
            raise ValueError("duplicate automatic marker coordinates")
        raw=z.read(record["image"])
        digest=hashlib.sha256(raw).hexdigest()
        with Image.open(io.BytesIO(raw)) as opened, opened.convert("L") as image:
            for q in predictions:
                x,y=q["source_x"],q["source_y"]
                c=min(range(len(starts)),key=lambda j:abs(x-starts[j]))
                width=min(manifest["settings"]["column_width"],image.width-starts[c])
                features=row_witnesses(image,left=starts[c],width=width,y=y,reference=ref)
                output.append({"page":record["page"],"page_index":i,"image_sha256":digest,
                               "source_xy":[x,y],"matched_reference":(x,y) not in fp_coords,
                               "features":features})
    return output


def study(rows):
    """Freeze the first two splits before scoring the untouched third split."""
    pages={}
    hashes={}
    for row in rows:
        page=row["page"]
        index=row["page_index"]
        digest=row["image_sha256"]
        if pages.setdefault(page,index)!=index or hashes.setdefault(digest,page)!=page:
            raise ValueError("duplicate image or inconsistent page index")
    discovery=[r for r in rows if r["page_index"]%4 in (0,1)]
    calibration=[r for r in rows if r["page_index"]%4==2]
    holdout=[r for r in rows if r["page_index"]%4==3]
    model=learn_conservative_veto(discovery,calibration)
    model["holdout"]=score_veto(holdout,model["rule"] or [])
    model["split_counts"]=[len({r["page"] for r in group}) for group in (discovery,calibration,holdout)]
    return model


def run(archive,output):
    if output.exists():
        raise FileExistsError(output)
    with zipfile.ZipFile(archive) as z:
        manifest=json.loads(z.read("dataset_manifest.json"))
        if manifest["format"]!="picture-capture-training-v3":
            raise ValueError("requires training-v3 archive")
        rows=capture_rows(z,manifest,0,len(manifest["page_records"]))
    report=study(rows)
    report.update(format="picture-capture-adaptive-row-rule-study-v1",
                  archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                  advisory_only=True,all_rows=rows,
                  warning="Hypothetical flags against saved PDIC; not a detector rerun or deletion permission")
    with output.open("x",encoding="utf-8") as stream:
        json.dump(report,stream,ensure_ascii=False,indent=2,allow_nan=False)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    result=run(args.archive,args.output)
    print({k:v for k,v in result.items() if k!="all_rows"})
