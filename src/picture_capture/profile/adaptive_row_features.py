"""Read-only typography and row-context witnesses for adaptive Profile studies.

A learned veto can challenge an existing marker, never create or delete it.
Feature values are dimensionless; no OCR or dictionary identity is used.
"""
from __future__ import annotations

import math
import numpy as np
from PIL import Image

from ..ordinary.compound_heads import _ink_runs

FEATURE_NAMES = (
    "leading_indent", "row_height", "leading_height", "leading_density",
    "leading_vs_rest", "first_component_width", "first_component_fill",
    "row_width", "row_density", "preceding_gap", "following_gap",
    "next_indent_delta", "next_height_ratio", "next_density_ratio",
    "leading_component_count", "front_empty_fraction",
)


def row_witnesses(image, *, left, width, y, reference):
    """Measure the first physical text band near a proposed separator.

    Return None for insufficient/boundary evidence, never synthetic zeroes.
    The caller must preserve uncertain candidates.
    """
    if not math.isfinite(reference) or reference<8 or not 0<=left<left+width<=image.width:
        return None
    scale=32/reference
    xsize=min(1400,max(1,round(width*scale)))
    top=y-round(reference)
    bottom=y+round(3.5*reference)
    if top<0 or bottom>image.height or bottom<=top:
        return None
    with image.crop((left,top,left+width,bottom)) as crop, crop.convert("L") as gray:
        with gray.resize((xsize,144),Image.Resampling.BOX) as reduced:
            ink=np.asarray(reduced)<170
    # Ignore an outer vertical-rule margin without discarding left-aligned text.
    if xsize<=128:
        return None
    ink[:,:2]=False;ink[:,-2:]=False
    runs=_ink_runs(ink.sum(1)>=3,1)
    candidates=[(a,b) for a,b in runs if b>28 and a<=52 and b-a>=3]
    if not candidates:
        return None
    a,b=min(candidates,key=lambda q:(abs(q[0]-32),q[0]))
    block=ink[a:b]
    xs=np.flatnonzero(block.any(0))
    if not xs.size:
        return None
    x0,x1=int(xs[0]),int(xs[-1])+1
    leading=block[:,x0:min(xsize,x0+64)]
    rest=block[:,min(xsize,x0+64):]
    if not leading.size or not rest.size:
        return None
    rows=np.flatnonzero(leading.any(1))
    components=_ink_runs(block.any(0),1)
    first,last=components[0]
    comp=block[:,first:last]
    previous=max((end for start,end in runs if end<=a),default=0)
    later=[(start,end) for start,end in runs if start>=b and end-start>=3]
    if not later:
        return None
    u,v=later[0]
    next_block=ink[u:v];nx=np.flatnonzero(next_block.any(0))
    if not nx.size:
        return None
    leading_density=float(leading.mean())
    row_density=float(block[:,x0:x1].mean())
    rest_density=float(rest.mean())
    return dict(zip(FEATURE_NAMES,(
        x0/32,(b-a)/32,(int(rows[-1])-int(rows[0])+1)/32,leading_density,
        leading_density/max(.01,rest_density),(last-first)/32,float(comp.mean()),
        (x1-x0)/xsize,row_density,(a-previous)/32,(u-b)/32,
        (int(nx[0])-x0)/32,(v-u)/max(1,b-a),
        float(next_block[:,nx[0]:nx[-1]+1].mean())/max(.01,row_density),
        sum(start<x0+64 for start,end in components),
        float(1-leading.any(0).mean()),
    )))


def rule_matches(features,rule):
    """An unavailable witness can never authorize a veto."""
    if features is None:
        return False
    for term in rule:
        value=features.get(term["feature"])
        if value is None or not math.isfinite(value):
            return False
        if term["op"]=="lt":
            if not value<term["threshold"]:
                return False
        elif term["op"]=="gt":
            if not value>term["threshold"]:
                return False
        else:
            raise ValueError("invalid visual rule operator")
    return bool(rule)


def _arrays(rows):
    values=np.asarray([[r["features"].get(name,np.nan) if r["features"] else np.nan
                        for name in FEATURE_NAMES] for r in rows],dtype=float)
    labels=np.asarray([bool(r["matched_reference"]) for r in rows])
    return values,labels


def score_veto(rows,rule):
    flags=[rule_matches(row["features"],rule) for row in rows]
    return {"retained_reference":sum(r["matched_reference"] and not f for r,f in zip(rows,flags)),
            "lost_reference":sum(r["matched_reference"] and f for r,f in zip(rows,flags)),
            "removed_unmatched":sum(not r["matched_reference"] and f for r,f in zip(rows,flags)),
            "retained_unmatched":sum(not r["matched_reference"] and not f for r,f in zip(rows,flags)),
            "unavailable_witnesses":sum(r["features"] is None for r in rows)}


def learn_conservative_veto(discovery,calibration):
    """Search bounded one/two-term rules, requiring no reference loss on both splits."""
    a,pa=_arrays(discovery);b,pb=_arrays(calibration)
    if (pa.sum()<100 or (~pa).sum()<20 or pb.sum()<50 or (~pb).sum()<5):
        return {"status":"insufficient_evidence","rule":None}
    if {r["page"] for r in discovery}&{r["page"] for r in calibration}:
        raise ValueError("discovery and calibration pages overlap")
    terms=[]
    for i,name in enumerate(FEATURE_NAMES):
        negative=a[~pa,i];negative=negative[np.isfinite(negative)]
        if negative.size<5:
            continue
        for threshold in np.unique(np.quantile(negative,np.linspace(.05,.95,19))):
            for op in ("lt","gt"):
                left=a[:,i]<threshold if op=="lt" else a[:,i]>threshold
                right=b[:,i]<threshold if op=="lt" else b[:,i]>threshold
                if (left&~pa).sum()<3:
                    continue
                terms.append((dict(feature=name,op=op,threshold=float(threshold)),left,right))
    best=None
    def consider(rule,aa,bb):
        nonlocal best
        if (aa&pa).any() or (bb&pb).any():
            return
        train=int((aa&~pa).sum());cal=int((bb&~pb).sum())
        if train<3 or cal<1:
            return
        score=(min(train,cal),train+cal,-len(rule))
        if best is None or score>best[0]:
            best=(score,rule)
    for i,(term,a0,b0) in enumerate(terms):
        consider([term],a0,b0)
        for other,a1,b1 in terms[i+1:]:
            if term["feature"]==other["feature"]:
                continue
            consider([term,other],a0&a1,b0&b1)
    if best is None:
        return {"status":"abstain","rule":None,"terms_tested":len(terms)}
    rule=best[1]
    return {"status":"candidate","rule":rule,"terms_tested":len(terms),
            "discovery":score_veto(discovery,rule),"calibration":score_veto(calibration,rule)}
