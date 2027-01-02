#!/usr/bin/env python3
"""Read-only corpus probe; image projections are observations, never entry labels.

No OCR, marker generation, profile activation or project-sidecar writes.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.webp'}


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def otsu(gray):
    hist = np.bincount(gray.ravel(), minlength=256).astype(float)
    mass = hist.cumsum()
    weighted = (hist * np.arange(256)).cumsum()
    denom = mass * (mass[-1] - mass)
    score = np.divide((weighted[-1]*mass - weighted*mass[-1])**2, denom,
                      out=np.zeros(256), where=denom>0)
    return int(score.argmax())


def gutter_positions(ink, multiplier):
    ww = ink.shape[1]
    xproj = ink.mean(axis=0)
    cutoff = min(.012, float(np.quantile(xproj,.5))*.22)*multiplier
    margin = max(1,round(ww*.06))
    return [(a,b) for a,b in runs(xproj <= cutoff)
            if b-a >= max(3,round(ww*.012)) and a >= ww*.13 and b <= ww*.87
            and float(xproj[max(0,a-margin):a].mean()) > .018
            and float(xproj[b:min(ww,b+margin)].mean()) > .018]


def probe(gray):
    """Describe the central page; never interpret projections as SECTIONs."""
    if gray.ndim != 2 or min(gray.shape) < 32:
        raise ValueError('expected 2D scan of at least 32 px per axis')
    h, w = gray.shape
    # Robust dimensions and fixed max resolution for comparable diagnostics.
    scale = min(1.0, 1400 / max(h, w))
    if scale < 1:
        with Image.fromarray(gray) as source, source.resize((max(1,round(w*scale)),max(1,round(h*scale))),Image.Resampling.BOX) as small:
            gray = np.asarray(small)
    h, w = gray.shape
    roi = gray[round(h*.06):round(h*.94), round(w*.04):round(w*.96)]
    threshold = otsu(roi)
    ink = roi <= min(210, threshold)
    fraction = float(ink.mean())
    if fraction < .003 or fraction > .65 or int(roi.max())-int(roi.min()) < 20:
        return dict(ink_fraction=round(fraction, 6), status='abstain_low_contrast_or_ink', gutter_candidates=[], row_band_counts=[], column_band_counts=[])
    ww = ink.shape[1]
    # Probe threshold sensitivity separately from the nominal observation.
    trials = [gutter_positions(ink, m) for m in (.7,1.,1.4)]
    gutters = trials[1]
    positions = [[round((a+b)/2/ww,4) for a,b in trial] for trial in trials]
    stable = all(len(p)==len(positions[1]) and all(abs(x-y)<=.015 for x,y in zip(p,positions[1])) for p in positions)
    cuts = [0] + [(a+b)//2 for a,b in gutters] + [ww]
    row_counts = []
    col_counts = []
    for a,b in zip(cuts,cuts[1:]):
        lane = ink[:,a:b]
        row_counts.append(sum(v-u >= 2 for u,v in runs(lane.mean(axis=1) > .015)))
        col_counts.append(sum(v-u >= 2 for u,v in runs(lane.mean(axis=0) > .015)))
    return dict(ink_fraction=round(fraction,6),status='observed',gutter_candidates=positions[1],gutter_sensitivity=positions,gutter_stable=stable,row_band_counts=row_counts,column_band_counts=col_counts)


def audit(root, output):
    root, output = root.resolve(), output.resolve()
    if not root.is_dir() or root == output or root in output.parents or output.exists():
        raise ValueError('require existing corpus and new external output directory')
    output.mkdir(parents=True)
    results = []
    duplicates = defaultdict(list)
    for group in sorted(root.iterdir()):
        if not group.is_dir() or group.is_symlink():
            continue
        for path in sorted(group.rglob('*')):
            if not path.is_file() or path.is_symlink() or path.suffix.lower() not in IMAGE_EXT or '_PictureCapture' in path.relative_to(group).parts:
                continue
            start = perf_counter()
            item = dict(dictionary=group.name,page=path.relative_to(group).as_posix())
            try:
                raw = path.read_bytes()
                item['sha256'] = hashlib.sha256(raw).hexdigest()
                duplicates[item['sha256']].append(group.name+'/'+item['page'])
                with Image.open(io.BytesIO(raw)) as image:
                    item.update(width=image.width,height=image.height,frames=getattr(image,'n_frames',1))
                    if item['frames'] != 1:
                        item['status'] = 'abstain_multiframe'
                    else:
                        with image.convert('L') as gray:
                            item.update(probe(np.asarray(gray)))
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                item.update(status='error',error=f'{type(exc).__name__}: {exc}')
            item['elapsed_ms'] = round(1000*(perf_counter()-start),2)
            results.append(item)
    groups = []
    for group in sorted({r['dictionary'] for r in results}):
        rows = [r for r in results if r['dictionary']==group]
        counts = Counter(len(r['gutter_candidates']) for r in rows if r['status']=='observed')
        groups.append(dict(dictionary=group,pages=len(rows),status=dict(Counter(r['status'] for r in rows)),gutter_hypothesis_histogram=dict(sorted(counts.items())),unstable_gutter_pages=sum(r.get('gutter_stable') is False for r in rows),median_ms=round(float(np.median([r['elapsed_ms'] for r in rows])),2)))
    report = dict(format='picture-capture-corpus-probe-v2',no_ocr=True,advisory_only=True,independent_labels=0,pages=len(results),statuses=dict(Counter(r['status'] for r in results)),duplicate_images=[v for v in duplicates.values() if len(v)>1],groups=groups,page_results=results)
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    fields=['dictionary','page','sha256','width','height','frames','status','ink_fraction','gutter_candidates','gutter_sensitivity','gutter_stable','row_band_counts','column_band_counts','elapsed_ms','error']
    with (output/'pages.csv').open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(results)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    report=audit(args.root,args.output)
    print(json.dumps({k:v for k,v in report.items() if k!='page_results'},ensure_ascii=False))
    return int(report['statuses'].get('error',0)>0 or not report['pages'])


if __name__=='__main__':
    raise SystemExit(main())
