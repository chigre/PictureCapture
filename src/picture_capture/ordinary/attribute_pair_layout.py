"""Profile-driven ordinary-entry layout anchors, independent of glyph height.

A pair of user-selected recurring visual attribute glyphs is matched in
relative lane bands. This module proposes entry starts; it neither reads PDIC
nor recognizes characters. A separate caller decides whether to publish.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image

from ..detection.dictionary_patterns import _tiled_correlation

SCALES = (.90, 1., 1.10)
DEFAULT_THRESHOLD = .76
MAX_PEAKS = 200
MAX_REDUCED_PIXELS = 12_000_000


@dataclass(frozen=True, slots=True)
class AttributePairHit:
    column: int
    x: int
    y: int
    first_x: int
    first_y: int
    second_x: int
    second_y: int
    first_score: float
    second_score: float


def capture_attribute_pair_profile(image: Image.Image, *,
                                   lane_left: int, lane_width: int, anchor_y: int,
                                   first_box: tuple[int, int, int, int],
                                   second_box: tuple[int, int, int, int]) -> dict[str, Any]:
    """Capture two same-row printed glyphs and the start of their entry.

    The user chooses crops; both glyphs may be arbitrary visual markers.
    Coordinates are canonical source pixels, converted to lane/page ratios.
    """
    if not 0 <= lane_left < lane_left + lane_width <= image.width:
        raise ValueError("invalid lane")
    if not 0 <= anchor_y < image.height:
        raise ValueError("invalid entry anchor")
    samples = []
    for box in (first_box, second_box):
        x0,y0,x1,y1 = box
        if not (lane_left <= x0 < x1 <= lane_left+lane_width
                and anchor_y <= y0 < y1 <= image.height):
            raise ValueError("sample outside lane or above entry")
        w,h=x1-x0,y1-y0
        if not (.003 <= h/image.width <= .10 and .35 <= w/h <= 2.5):
            raise ValueError("invalid glyph size")
        with image.crop(box) as crop, crop.convert("L") as gray:
            tw,th=max(8,round(w*32/max(w,h))),max(8,round(h*32/max(w,h)))
            with gray.resize((tw,th),Image.Resampling.BOX) as reduced:
                bitmap=np.asarray(reduced,dtype=np.uint8)
                if bitmap.std() < 10:
                    raise ValueError("blank or low-contrast glyph sample")
                samples.append({"size":[tw,th],"bitmap":bitmap.tobytes().hex(),
                                "width_ratio":w/image.width,"height_ratio":h/image.width,
                                "column_center":((x0+x1)/2-lane_left)/lane_width})
    a,b=samples
    separation=b["column_center"]-a["column_center"]
    if not .04<=separation<=.70:
        raise ValueError("两个图案须按从左到右顺序框选，且距离合理")
    separation_range = ([.09,.255] if .09<=separation<=.255 else
                        [max(.02,separation*.72),min(.75,separation*1.28)])
    ay=(first_box[1]+first_box[3])/2
    by=(second_box[1]+second_box[3])/2
    if abs(ay-by)>max(first_box[3]-first_box[1],second_box[3]-second_box[1])*.25:
        raise ValueError("attribute samples must be on the same row")
    profile={"version":1,"samples":samples,
             "anchor_offset_ratio":(ay-anchor_y)/image.width,
             "center_radii":[.11,.14],
             "separation_range":separation_range}
    validate_attribute_pair_profile(profile)
    return profile


def validate_attribute_pair_profile(profile: dict[str, Any]) -> None:
    if not isinstance(profile,dict) or profile.get("version")!=1:
        raise ValueError("invalid attribute layout profile")
    samples=profile.get("samples")
    if not isinstance(samples,list) or len(samples)!=2:
        raise ValueError("two attribute samples required")
    for sample in samples:
        w,h=sample["size"]
        if type(w) is not int or type(h) is not int or not (8<=w<=32 and 8<=h<=32):
            raise ValueError("invalid sample dimensions")
        raw=bytes.fromhex(sample["bitmap"])
        if len(raw)!=w*h or np.std(np.frombuffer(raw,dtype=np.uint8))<10:
            raise ValueError("invalid sample pixels")
        wr,hr=float(sample["width_ratio"]),float(sample["height_ratio"])
        if not (.003<=hr<=.10 and .35<=wr/hr<=2.5):
            raise ValueError("invalid sample ratios")
        if not 0<=float(sample["column_center"])<=1:
            raise ValueError("invalid sample position")
    if not float(samples[0]["column_center"])<float(samples[1]["column_center"]):
        raise ValueError("samples must be ordered left to right")
    radii=profile["center_radii"]
    if len(radii)!=2 or not all(.02<=float(v)<=.35 for v in radii):
        raise ValueError("invalid search radii")
    lo,hi=map(float,profile["separation_range"])
    separation=float(samples[1]["column_center"])-float(samples[0]["column_center"])
    if not 0<lo<=separation<=hi<=.75:
        raise ValueError("invalid separation range")
    if not 0<float(profile["anchor_offset_ratio"])<=.15:
        raise ValueError("invalid anchor offset")


def _peaks(gray, sample, *, page_width, sx, sy, left, right, threshold):
    band=gray[:,left:right]
    if band.size==0:
        return []
    raw=bytes.fromhex(sample["bitmap"])
    tw,th=sample["size"]
    results=[]
    with Image.frombytes("L",(tw,th),raw) as template:
        for scale in SCALES:
            w=max(8,round(sample["width_ratio"]*page_width*sx*scale))
            h=max(8,round(sample["height_ratio"]*page_width*sy*scale))
            with template.resize((w,h),Image.Resampling.BOX) as resized:
                t=np.asarray(resized,dtype=np.float32)/255.
            scores=_tiled_correlation(band,t)
            if not scores.size:
                continue
            for count in range(MAX_PEAKS+1):
                y,x=np.unravel_index(int(np.argmax(scores)),scores.shape)
                score=float(scores[y,x])
                if score<threshold:
                    break
                if count==MAX_PEAKS:
                    raise ValueError("ambiguous attribute glyph: too many peaks")
                results.append((score,left+x+w//2,y+h//2))
                dx,dy=max(1,w//2),max(1,h//2)
                scores[max(0,y-dy):y+dy+1,max(0,x-dx):x+dx+1]=-1.
    kept=[]
    for score,x,y in sorted(results,reverse=True):
        if all(abs(y-b)>15 or abs(x-a)>15 for _,a,b in kept):
            kept.append((score,x,y))
    return kept


def match_attribute_pair_layout(image: Image.Image, column_starts, column_widths,
                                profile: dict[str, Any], *, threshold=DEFAULT_THRESHOLD,
                                bottom: int | None=None) -> list[AttributePairHit]:
    """Detect repeated visual structure without physical-row or head-height gates.

    Both attributes must match within one lane, share a baseline, and have
    the expected horizontal separation. Returned y is a coarse proposal,
    not a guarantee that a final separator avoids ink.
    """
    validate_attribute_pair_profile(profile)
    if not math.isfinite(threshold) or not .60<=threshold<=.99:
        raise ValueError("invalid attribute similarity")
    starts,widths=list(column_starts),list(column_widths)
    if not starts or len(starts)!=len(widths):
        raise ValueError("invalid column geometry")
    if any(not math.isfinite(float(x)) or not math.isfinite(float(w))
           or w<=0 or x<0 or x>=image.width for x,w in zip(starts,widths)):
        raise ValueError("invalid column geometry")
    if bottom is None:
        bottom=image.height
    if not 0<bottom<=image.height:
        raise ValueError("invalid body bottom")
    samples=profile["samples"]
    nominal=float(samples[0]["height_ratio"])*image.width
    factor=min(1.,32./nominal)
    sw,sh=max(1,round(image.width*factor)),max(1,round(image.height*factor))
    if sw*sh>MAX_REDUCED_PIXELS:
        raise ValueError("attribute search image too large")
    with image.convert("L") as g, g.resize((sw,sh),Image.Resampling.LANCZOS) as reduced:
        gray=np.asarray(reduced,dtype=np.float32)/255.
    sx,sy=sw/image.width,sh/image.height
    lo,hi=map(float,profile["separation_range"])
    offset=float(profile["anchor_offset_ratio"])*image.width
    found=[]
    for col,(left,width) in enumerate(zip(starts,widths)):
        groups=[]
        for sample,radius in zip(samples,profile["center_radii"]):
            center=float(sample["column_center"])
            radius=float(radius)
            l=max(0,round((left+max(0.,center-radius)*width)*sx))
            r=min(sw,round((left+min(1.,center+radius)*width)*sx))
            groups.append(_peaks(gray,sample,page_width=image.width,sx=sx,sy=sy,
                                 left=l,right=r,threshold=threshold))
        pairs=[]
        for a,ax,ay in groups[0]:
            for b,bx,by in groups[1]:
                if abs(ay-by)>8 or not lo*width*sx<=bx-ax<=hi*width*sx:
                    continue
                y=round(ay/sy-offset)
                if not 0<=y<bottom or ay/sy>=bottom or by/sy>=bottom:
                    continue
                pairs.append(AttributePairHit(col,round(left),y,round(ax/sx),round(ay/sy),
                                              round(bx/sx),round(by/sy),a,b))
        kept=[]
        for hit in sorted(pairs,key=lambda v:min(v.first_score,v.second_score),reverse=True):
            if all(abs(hit.first_y-other.first_y)>30/(2*sy) for other in kept):
                kept.append(hit)
        found.extend(sorted(kept,key=lambda hit:hit.y))
    return found


@dataclass(frozen=True, slots=True)
class AttributePairSeparator:
    hit: AttributePairHit
    separator_y: int | None
    coarse_ink_count: int


def _tall_head_upper_gap(pixels, hit, x0, x1, nominal, *, lower_bound):
    """Conservative second pass for a tall head plus short aligned upper label.

    The first empty three-row band above the coarse separator must be close,
    and the intervening ink must have two aligned front regions and a blank
    trailing region. Never search past the first gap or a preceding head.
    A normal full-width prose line is not evidence for this exception.
    """
    y=hit.y
    start=max(1,lower_bound,y-round(.65*nominal))
    if start>=y:
        return None
    band=np.count_nonzero(pixels[start-1:y+2,x0:x1]<128,axis=1)
    gaps=[v for v in range(start,y) if not band[v-start:v-start+3].any()]
    if not gaps:
        return None
    candidate=max(gaps)
    # Relative to the first lower attribute marker: left display glyph,
    # short upper attribute/number, then empty space, not a body line.
    split=hit.first_x-round(1.4*nominal)
    label_end=hit.first_x+round(3.*nominal)
    if not x0<split<label_end<x1:
        return None
    top=candidate+2
    if top>=y+2:
        return None
    ink=pixels[top:y+2,x0:x1]<128
    left=ink[:,:split-x0].any(axis=1)
    label=ink[:,split-x0:label_end-x0].any(axis=1)
    if (not left.any() or not label.any()
            or left.mean()<.80 or label.mean()<.60
            or ink[:,label_end-x0:].any()):
        return None
    left_on=int(np.argmax(left))
    label_on=int(np.argmax(label))
    if left_on>round(.10*nominal) or abs(left_on-label_on)>round(.20*nominal):
        return None
    return candidate


def refine_attribute_pair_separators(image: Image.Image, hits, column_widths,
                                     profile: dict[str, Any], *,
                                     allow_tall_head_recovery=False) -> list[AttributePairSeparator]:
    """Find a three-row empty ink band close to the learned anchor.

    Never turn an unresolved proposal into a certified separator. The caller
    must retain it for review instead of publishing the coarse coordinate.
    This checks the lane interior, excluding a narrow vertical-rule margin.
    """
    validate_attribute_pair_profile(profile)
    widths=list(column_widths)
    nominal=float(profile["samples"][0]["height_ratio"])*image.width
    radius=max(2,round(nominal*.185))
    margin=max(1,round(nominal*.046))
    with image.convert("L") as gray:
        pixels=np.asarray(gray)
    result=[]
    hits=list(hits)
    for hit in hits:
        if not 0<=hit.column<len(widths) or not 0<=hit.y<image.height:
            raise ValueError("invalid hit geometry")
        width=float(widths[hit.column])
        if not math.isfinite(width) or width<=2*margin:
            raise ValueError("invalid lane width")
        x0=max(0,round(hit.x)+margin)
        x1=min(image.width,round(hit.x+width)-margin)
        if x1<=x0:
            raise ValueError("empty lane interior")
        y=hit.y
        coarse=int(np.count_nonzero(pixels[max(0,y-1):min(image.height,y+2),x0:x1]<128))
        y0=max(1,y-radius)
        y1=min(image.height-1,y+radius+1)
        band=np.count_nonzero(pixels[y0-1:y1+1,x0:x1]<128,axis=1)
        possible=[yy for yy in range(y0,y1) if not band[yy-y0:yy-y0+3].any()]
        refined=min(possible,key=lambda yy:(abs(yy-y),yy)) if possible else None
        if refined is None and allow_tall_head_recovery:
            # Do not cross the previous detected attribute pair. A generous
            # upper search is allowed only for the independently witnessed
            # tall-head/short-label structure, never for ordinary prose.
            previous=max((old.first_y for old in hits
                          if old.column==hit.column and old.y<hit.y),default=0)
            refined=_tall_head_upper_gap(pixels,hit,x0,x1,nominal,
                                         lower_bound=previous+1)
        result.append(AttributePairSeparator(hit,refined,coarse))
    return result
