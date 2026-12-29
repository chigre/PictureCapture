"""Learn a recurring entry-prefix glyph from labelled visual neighborhoods.

Independent discovery and read-only whole-page proposals. No OCR, dictionary
identity, PDIC publication or automatic replacement of a legacy Profile.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from PIL import Image

from ..ordinary.attribute_pair_layout import _peaks, MAX_REDUCED_PIXELS
from ..ordinary.compound_heads import _ink_runs
from .adaptive_visual import (
    WIDTH, HEIGHT, PRE, MAX_SAMPLES, DISCOVERY_THRESHOLD, _local_matches,
)


@dataclass(frozen=True, slots=True)
class SingleAnchorHit:
    column: int
    x: int
    y: int
    glyph_x: int
    glyph_y: int
    score: float


def _validate_windows(positive, negative):
    if not (12 <= len(positive) <= MAX_SAMPLES and 8 <= len(negative) <= MAX_SAMPLES):
        raise ValueError("need 12–64 positive and 8–64 comparison windows")
    if any(len({p.page for p in group}) < 2 for group in (positive, negative)):
        raise ValueError("need multiple pages per label")
    keys = [(p.page, p.lane, p.y) for p in positive + negative]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate or conflicting windows")
    for p in positive + negative:
        if (p.pixels.shape != (HEIGHT, WIDTH) or not np.isfinite(p.pixels).all()
                or p.pixels.min() < 0 or p.pixels.max() > 1
                or p.lane_width <= 0 or p.page_width < p.lane_width):
            raise ValueError("invalid sample window")


def _prefix_templates(positive):
    """First isolated ink component only; allow narrow brackets or bullets."""
    templates = []
    # At most twelve distinct-page/position seeds; no arbitrary word crops.
    seeds = list(dict.fromkeys([next(i for i,p in enumerate(positive) if p.page == name)
                                for name in dict.fromkeys(p.page for p in positive)]
                               + list(range(0,len(positive),max(1,len(positive)//6)))))[:12]
    for index in seeds:
        ink = positive[index].pixels < .70
        for y0,y1 in _ink_runs(ink[:, :130].sum(axis=1) >= 2, 1):
            if not 7 <= y1-y0 <= 52 or not PRE-5 <= y0 <= PRE+44:
                continue
            runs = _ink_runs(ink[y0:y1, :].any(axis=0), 1)
            if not runs:
                continue
            x0,x1 = runs[0]
            if not (2 <= x0 <= 80 and 3 <= x1-x0 <= 48):
                continue
            # A small blank interval separates this visual prefix from text.
            if len(runs)>1 and runs[1][0]-x1 < 2:
                continue
            box=(x0-2,max(0,y0-2),min(WIDTH,x1+2),min(HEIGHT,y1+2))
            if .15 <= (box[2]-box[0])/(box[3]-box[1]) <= 2.0:
                templates.append((index,box))
    return templates[:96]


def _stable_mask(obs, cx, cy, *, threshold):
    return ((obs[:,0] >= threshold) & (abs(obs[:,1]-cx) <= 9)
            & (abs(obs[:,2]-cy) <= 7))


def validate_single_anchor(profile):
    if not isinstance(profile,dict) or type(profile.get("version")) is not int or profile["version"]!=1:
        raise ValueError("invalid single-anchor profile")
    sample=profile["sample"]
    w,h=sample["size"]
    if type(w) is not int or type(h) is not int or not (8<=w<=32 and 8<=h<=32):
        raise ValueError("invalid sample size")
    raw=bytes.fromhex(sample["bitmap"])
    if len(raw)!=w*h or np.std(np.frombuffer(raw,dtype=np.uint8))<10:
        raise ValueError("invalid sample pixels")
    wr,hr=sample["width_ratio"],sample["height_ratio"]
    center=sample["column_center"]
    radius=profile["center_radius"]
    offset=profile["anchor_offset_ratio"]
    threshold=profile["threshold"]
    values=(wr,hr,center,radius,offset,threshold)
    if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):
        raise ValueError("invalid single-anchor numeric field")
    if not (.008<=hr<=.12 and .10<=wr/hr<=2.5 and 0<center<=.20
            and .01<=radius<=.08 and 0<offset<=.15 and .60<=threshold<=.99):
        raise ValueError("single-anchor bounds invalid")
    return profile


def learn_single_anchor(positives, negatives):
    """Require strong cross-page support and low firing on comparison windows."""
    positive,negative=list(positives),list(negatives)
    _validate_windows(positive,negative)
    candidates=_prefix_templates(positive)
    best=None
    for index,box in candidates:
        x0,y0,x1,y1=box
        template=positive[index].pixels[y0:y1,x0:x1]
        a=_local_matches(template,box,positive)
        b=_local_matches(template,box,negative)
        cx,cy=(x0+x1)/2,(y0+y1)/2
        hit=_stable_mask(a,cx,cy,threshold=DISCOVERY_THRESHOLD)
        # Every comparison window is tested, including coincident locations.
        neg=_stable_mask(b,cx,cy,threshold=DISCOVERY_THRESHOLD)
        external=np.asarray([p.page!=positive[index].page for p in positive])
        if external.sum()<4 or hit.mean()<.90 or neg.mean()>.05 or hit[external].mean()<.90:
            continue
        if any(hit[[p.page==name for p in positive]].mean()<.80 for name in {p.page for p in positive}):
            continue
        score=(float(hit[external].mean()),float(hit.mean()-neg.mean()),
               float(a[hit,0].mean()),-index,-y0,-x0)
        if best is None or score>best[0]:
            best=(score,index,box,a,hit,neg)
    summary={"candidate_templates":len(candidates),"positive_windows":len(positive),
             "comparison_windows":len(negative)}
    if best is None:
        return dict(summary,status="abstain",profile=None)
    _,index,box,a,hit,neg=best
    x0,y0,x1,y1=box
    pixels=np.rint(positive[index].pixels[y0:y1,x0:x1]*255).astype(np.uint8)
    w,h=x1-x0,y1-y0
    tw,th=max(8,round(w*32/max(w,h))),max(8,round(h*32/max(w,h)))
    with Image.fromarray(pixels) as image, image.resize((tw,th),Image.Resampling.BOX) as reduced:
        bitmap=np.asarray(reduced).tobytes().hex()
    center=float(np.median(a[hit,1]))/WIDTH
    offset=float(np.median(a[hit,2]-PRE))/WIDTH
    profile={"version":1,"threshold":DISCOVERY_THRESHOLD,
             "sample":{"size":[tw,th],"bitmap":bitmap,"width_ratio":w/WIDTH,
                       "height_ratio":h/WIDTH,"column_center":center},
             "anchor_offset_ratio":offset,
             "center_radius":min(.08,max(.025,float(np.max(abs(a[hit,1]/WIDTH-center)))+.025))}
    try:
        validate_single_anchor(profile)
    except (ValueError,TypeError,KeyError):
        return dict(summary,status="abstain",profile=None,reason="unstable_anchor_geometry")
    return dict(summary,status="candidate",profile=profile,positive_coverage=float(hit.mean()),
                comparison_firing=float(neg.mean()),
                seed={"page":positive[index].page,"lane":positive[index].lane,
                      "y":positive[index].y,"box_normalized":list(box)})


def match_single_anchor(image, starts, widths, profile, *, top=0, bottom=None):
    """Whole-page coarse proposals only; never certified as safe separators."""
    validate_single_anchor(profile)
    starts,widths=list(starts),list(widths)
    if not starts or len(starts)!=len(widths):
        raise ValueError("invalid lanes")
    if any(type(v) is not int for v in starts+widths):
        raise ValueError("integer source lanes required")
    if any(x<0 or w<=0 or x+w>image.width for x,w in zip(starts,widths)) or any(
            x+w>n for x,w,n in zip(starts,widths,starts[1:])):
        raise ValueError("overlapping or out-of-page lanes")
    bottom=image.height if bottom is None else bottom
    if not 0<=top<bottom<=image.height:
        raise ValueError("invalid body bounds")
    sample=profile["sample"]
    center,radius=sample["column_center"],profile["center_radius"]
    hits=[]
    for column,(left,width) in enumerate(zip(starts,widths)):
        nominal=sample["height_ratio"]*width
        factor=min(1.,32./nominal)
        x0=max(left,math.floor(left+(center-radius)*width-nominal))
        x1=min(left+width,math.ceil(left+(center+radius)*width+nominal))
        if x1<=x0:
            continue
        sw,sh=max(1,round((x1-x0)*factor)),max(1,round((bottom-top)*factor))
        if sw*sh>MAX_REDUCED_PIXELS:
            raise ValueError("single-anchor search exceeds pixel budget")
        with image.crop((x0,top,x1,bottom)) as crop,crop.convert("L") as gray:
            with gray.resize((sw,sh),Image.Resampling.LANCZOS) as reduced:
                pixels=np.asarray(reduced,dtype=np.float32)/255.
        sx,sy=sw/(x1-x0),sh/(bottom-top)
        proposals=[]
        for score,x,y in _peaks(pixels,sample,page_width=width,sx=sx,sy=sy,
                                left=0,right=sw,threshold=profile["threshold"]):
            gx,gy=round(x0+x/sx),round(top+y/sy)
            anchor=round(gy-profile["anchor_offset_ratio"]*width)
            if abs((gx-left)/width-center)<=radius and top<=anchor<bottom:
                proposals.append(SingleAnchorHit(column,left,anchor,gx,gy,score))
        kept=[]
        for hit in sorted(proposals,key=lambda h:(-h.score,h.y,h.glyph_x)):
            if all(abs(hit.y-q.y)>nominal*.5 for q in kept):
                kept.append(hit)
        hits.extend(sorted(kept,key=lambda h:h.y))
    return hits
