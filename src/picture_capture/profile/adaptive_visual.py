"""Discover a recurring pair of visual layout witnesses from labelled starts.

No character recognition, dictionary-name rules or production writes. Learning
is bounded and can abstain. Other headword strategies remain unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from ..detection.dictionary_patterns import _tiled_correlation
from ..ordinary.attribute_pair_layout import validate_attribute_pair_profile
from ..ordinary.compound_heads import _ink_runs

WIDTH, HEIGHT, PRE = 590, 140, 16
MAX_SAMPLES = 64
MAX_TEMPLATES = 128
DISCOVERY_THRESHOLD = .76


@dataclass(frozen=True)
class AnchorPatch:
    pixels: np.ndarray
    page: str
    lane: int
    y: int
    lane_width: int
    page_width: int


def anchor_patch(image, *, page, lane, left, width, y):
    """Normalize a fixed relative neighborhood, not a recognized word."""
    scale = width / WIDTH
    top = y - round(PRE * scale)
    bottom = top + round(HEIGHT * scale)
    if not (0 <= left < left+width <= image.width and 0 <= top < bottom <= image.height):
        return None
    with image.crop((left, top, left+width, bottom)) as crop, crop.convert("L") as gray:
        with gray.resize((WIDTH, HEIGHT), Image.Resampling.BOX) as reduced:
            pixels = np.asarray(reduced, dtype=np.float32) / 255.
    return AnchorPatch(pixels, str(page), lane, y, width, image.width)


def _templates(positives):
    result = []
    for index in sorted({0, 1, len(positives)//8, len(positives)//4}):
        ink = positives[index].pixels < .70
        for y0,y1 in _ink_runs(ink[:,70:540].sum(1)>=2, 1):
            if not 12<=y1-y0<=42 or not PRE<=y0<100:
                continue
            for x0,x1 in _ink_runs(ink[y0:y1].sum(0)>=1, 1):
                if not 12<=x1-x0<=43 or x0<55 or x1>550:
                    continue
                l,t,r,b=max(0,x0-2),max(0,y0-2),min(WIDTH,x1+2),min(HEIGHT,y1+2)
                if .5<=(r-l)/(b-t)<=1.7:
                    result.append((index,(l,t,r,b)))
    if len(result)>MAX_TEMPLATES:
        raise ValueError("too many visual hypotheses; choose a simpler sample")
    return result


def _local_matches(template, box, samples):
    x0,y0,x1,y1=box
    l,r=max(0,x0-52),min(WIDTH,x1+52)
    t,b=max(0,y0-18),min(HEIGHT,y1+18)
    h=b-t
    th,tw=template.shape
    # Stacked regions share one FFT pass; boundary-crossing windows are
    # explicitly discarded, so one sample cannot borrow pixels from another.
    strip=np.concatenate([s.pixels[t:b,l:r] for s in samples],axis=0)
    scores=_tiled_correlation(strip,template)
    hits=[]
    for j in range(len(samples)):
        band=scores[j*h:j*h+h-th+1,:]
        yy,xx=np.unravel_index(band.argmax(),band.shape)
        hits.append((float(band[yy,xx]),l+xx+tw/2,t+yy+th/2))
    return np.asarray(hits)


def _pair_mask(a,b,distance):
    """Two strong appearances on the same row and at compatible spacing."""
    dx=b[:,1]-a[:,1]
    return ((a[:,0]>=DISCOVERY_THRESHOLD)&(b[:,0]>=DISCOVERY_THRESHOLD)
            &(abs(a[:,2]-b[:,2])<=5)
            &(dx>=max(12,distance-45))&(dx<=distance+45))


def _profile(seed, boxes, a, b, accepted):
    """Learn normalized centers, offset and relation bounds; retain glyph pixels."""
    scale=seed.lane_width/WIDTH
    samples=[]
    radii=[]
    for box,observations in zip(boxes,(a,b)):
        l,t,r,d=box
        pixels=np.rint(seed.pixels[t:d,l:r]*255).astype(np.uint8)
        w,h=r-l,d-t
        tw,th=max(8,round(w*32/max(w,h))),max(8,round(h*32/max(w,h)))
        with Image.fromarray(pixels) as im, im.resize((tw,th),Image.Resampling.BOX) as normalized:
            bitmap=np.asarray(normalized).tobytes().hex()
        positions=observations[accepted,1]/WIDTH
        center=float(np.median(positions))
        samples.append({"size":[tw,th],"bitmap":bitmap,"width_ratio":w*scale/seed.page_width,
                        "height_ratio":h*scale/seed.page_width,"column_center":center})
        radii.append(float(min(.35,max(.08,np.max(abs(positions-center))+.05))))
    distances=(b[accepted,1]-a[accepted,1])/WIDTH
    center_delta=samples[1]["column_center"]-samples[0]["column_center"]
    lo=max(.02,min(float(distances.min()),center_delta)-.05)
    hi=min(.75,max(float(distances.max()),center_delta)+.05)
    offset=float(np.median(a[accepted,2]-PRE))*scale/seed.page_width
    profile={"version":1,"samples":samples,"center_radii":radii,
             "separation_range":[lo,hi],"anchor_offset_ratio":offset}
    validate_attribute_pair_profile(profile)
    return profile


def learn_attribute_pair(positives, negatives):
    """Return a disabled proposal, evidence and explicit abstention if needed.

    Negatives are caller-labelled comparison windows, not proof of no head.
    Calibration and full-page validation must be performed independently.
    """
    positives,negatives=list(positives),list(negatives)
    if not (12<=len(positives)<=MAX_SAMPLES and 8<=len(negatives)<=MAX_SAMPLES):
        raise ValueError("need 12–64 positive and 8–64 negative windows")
    if len({p.page for p in positives})<2 or len({p.page for p in negatives})<2:
        raise ValueError("need samples from multiple pages")
    keys=[(p.page,p.lane,p.y) for p in positives+negatives]
    if len(set(keys))!=len(keys):
        raise ValueError("duplicate or conflicting labelled windows")
    for p in positives+negatives:
        if p.pixels.shape!=(HEIGHT,WIDTH) or not np.isfinite(p.pixels).all() or p.pixels.min()<0 or p.pixels.max()>1:
            raise ValueError("invalid normalized window")
    candidates=_templates(positives)
    results=[]
    for index,box in candidates:
        l,t,r,b=box
        template=positives[index].pixels[t:b,l:r]
        results.append((_local_matches(template,box,positives),_local_matches(template,box,negatives)))
    pairs=[]
    for i,(index,a_box) in enumerate(candidates):
        for j,(other,b_box) in enumerate(candidates):
            if index!=other:
                continue
            ax,ay=(a_box[0]+a_box[2])/2,(a_box[1]+a_box[3])/2
            bx,by=(b_box[0]+b_box[2])/2,(b_box[1]+b_box[3])/2
            if not 25<=bx-ax<=220 or abs(ay-by)>7:
                continue
            a,an=results[i];b,bn=results[j]
            p=_pair_mask(a,b,bx-ax);n=_pair_mask(an,bn,bx-ax)
            coverage,fire=float(p.mean()),float(n.mean())
            if coverage<.85 or fire>.10:
                continue
            quality=float(np.minimum(a[p,0],b[p,0]).mean())
            pairs.append((coverage-fire,coverage,-fire,quality,-i,-j,p))
    summary={"positive_windows":len(positives),"negative_windows":len(negatives),
             "candidate_templates":len(candidates),"qualified_pairs":len(pairs),
             "discovery_threshold":DISCOVERY_THRESHOLD}
    if not pairs:
        return dict(summary,status="abstain",config=None)
    best=max(pairs,key=lambda row:row[:6]);i,j=-best[4],-best[5]
    seed_index,box=candidates[i]
    seed=positives[seed_index]
    boxes=(box,candidates[j][1]);a,b=results[i][0],results[j][0]
    profile=_profile(seed,boxes,a,b,best[6])
    return dict(summary,status="candidate",positive_coverage=best[1],negative_firing=-best[2],
                mean_pair_similarity=best[3],seed={"page":seed.page,"lane":seed.lane,"y":seed.y,"boxes_normalized":boxes},
                config={"version":1,"enabled":False,"threshold":DISCOVERY_THRESHOLD,"profile":profile})
