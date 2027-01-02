"""Learn competing visual Profile models directly from confirmed saved pages.

The user explicitly confirms the selected PDIC files. Body controls are proxy
negatives. The calibration winner is frozen before any holdout evaluation.
No model activation, drawing, deletion or project settings write occurs.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
import hashlib
import io
from itertools import product
import math
from pathlib import Path

import numpy as np
from PIL import Image

from ..io.formats import parse_pdic_bytes, pdic_path
from ..ordinary.attribute_pair_audit import _pdic_bytes
from ..ordinary.attribute_pair_workflow import (
    attribute_pair_geometry, page_input_revision,
)
from ..ordinary.compound_heads import _ink_runs
from ..preprocess.analysis_image import normalize_page_rgb
from .adaptive_bundle import create_bundle, digest, make_model
from .adaptive_review import review_adaptive_bundles
from .adaptive_layout_groups import (
    LAYOUT_DISTANCE, classify_layout, discover_layout_groups, layout_signature, supported_mixture,
)
from .adaptive_sampling import parity_counts, partition_selected_pages
from .adaptive_single_anchor import learn_single_anchor
from .adaptive_visual import WIDTH, HEIGHT, PRE, anchor_patch, learn_attribute_pair

MIN_PAGES=9
MAX_PAGES=24
THRESHOLDS=(.72,.76,.80)
MIN_REFERENCE=30
MIN_PAGE_PRECISION=.80
MIN_PAGE_RECALL=.80


def split_confirmed_pages(indices, page_count, *, source_indices=None):
    """Deterministic, parity-aware split, fixed before evaluating any labels."""
    chosen=list(indices)
    if (not MIN_PAGES<=len(chosen)<=MAX_PAGES
            or any(type(i) is not int or not 0<=i<page_count for i in chosen)
            or len(chosen)!=len(set(chosen))):
        raise ValueError(f"请选择 {MIN_PAGES}–{MAX_PAGES} 张不同的已校对页面")
    original={i:i for i in chosen} if source_indices is None else source_indices
    return partition_selected_pages(chosen,original)


def proxy_body_rows(image, *, left, width, anchors, reference, top, bottom):
    """Ink-bearing physical rows, away from every saved anchor in the lane."""
    margin=max(2,round(reference*.10))
    if not 8<=reference<=image.height or width<=2*margin:
        return []
    with image.crop((left+margin,top,left+width-margin,bottom)) as crop,crop.convert("L") as gray:
        counts=np.count_nonzero(np.asarray(gray)<170,axis=1)
    runs=_ink_runs(counts>=max(3,round(reference*.10)),max(1,round(reference*.10)))
    return [y for a,b in runs
            if .22*reference<=b-a<=1.5*reference
            for y in [max(top,top+a-round(reference*.10))]
            if all(abs(y-v)>=reference*.9 for v in anchors)]


def _sample(pool, count=8):
    if len(pool)<=count:
        return pool
    return [pool[round(i*(len(pool)-1)/(count-1))] for i in range(count)]


def _collect_windows(image, existing, starts, widths, geo, reference, page, *, sections, allowed):
    """Same positives; pair and prefix discovery use separate proxy controls."""
    lanes=[[] for _ in starts]
    for e in existing:
        c=min(range(len(starts)),key=lambda i:abs(e.x-starts[i]))
        if abs(e.x-starts[c])<=max(12,.10*widths[c]) and geo.top<=e.y<geo.bottom:
            lanes[c].append(int(e.y))
    positives=[];pair_controls=[];prefix_controls=[]
    for c,(x,w) in enumerate(zip(starts,widths)):
        ys=sorted(set(lanes[c]))
        positives.extend((c,y) for y in ys)
        pair_controls.extend((c,(a+b)//2) for a,b in zip(ys,ys[1:]) if b-a>w*.34)
        prefix_controls.extend((c,y) for y in proxy_body_rows(
            image,left=x,width=w,anchors=ys,reference=reference,
            top=int(geo.top),bottom=int(geo.bottom)))
    def patches(pool):
        eligible=[]
        for c,y in pool:
            scale=widths[c]/WIDTH
            top=y-round(PRE*scale)
            bottom=top+round(HEIGHT*scale)
            # The complete visual neighborhood must belong to one body
            # region, not straddle an excluded interval or Section boundary.
            if not geo.top<=top<bottom<=geo.bottom:
                continue
            if sections and not any(s.top_v<=top and bottom<=s.bottom_v for s in sections):
                continue
            if not all(allowed(starts[c],v) for v in (top,y,bottom-1)):
                continue
            eligible.append((c,y))
        output=[]
        for c,y in _sample(eligible):
            p=anchor_patch(image,page=page,lane=c,left=starts[c],width=widths[c],y=y)
            if p is not None:
                output.append(p)
        return output
    return patches(positives),patches(pair_controls),patches(prefix_controls)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _page_counts(report):
    comp=report["comparison"]
    return {"tp":len(comp["matched"]),"fp":len(comp["new_candidates"]),
            "fn":len(comp["existing_only_preserve"]),
            "unresolved":len(comp["review_required"]),
            "ambiguous":sum(g["status"]=="ambiguous" for g in report["groups"]),
            "partial":bool(report["comparison_is_partial"])}


def _totals(rows):
    result={key:sum(r[key] for r in rows) for key in (
        "tp","fp","fn","unresolved","ambiguous","partial")}
    tp,fp,fn=(result[k] for k in ("tp","fp","fn"))
    return dict(result,pages=len(rows),reference=tp+fn,
                precision=tp/max(1,tp+fp),recall=tp/max(1,tp+fn),
                f1=2*tp/max(1,2*tp+fp+fn),
                min_page_precision=min((r["tp"]/max(1,r["tp"]+r["fp"]) for r in rows),default=0.),
                min_page_recall=min((r["tp"]/max(1,r["tp"]+r["fn"]) for r in rows),default=0.))


def _rank(attempt):
    s=attempt["summary"]
    return (s["partial"],s["ambiguous"],s["fp"]+s["fn"],
            s["unresolved"],len(attempt["bundle"]["models"]),attempt["bundle"]["sha256"])


def _gate(stats):
    """Conservative review recommendation, not production authorization."""
    return (stats["pages"]>=3 and stats["reference"]>=MIN_REFERENCE
            and not stats["partial"] and not stats["ambiguous"]
            and stats["precision"]>=.95 and stats["recall"]>=.90 and stats["f1"]>=.95
            and stats["min_page_precision"]>=MIN_PAGE_PRECISION
            and stats["min_page_recall"]>=MIN_PAGE_RECALL)


def _learn_visual_candidate(positives, controls, learner):
    p,n=positives[:64],controls[:64]
    if (len(p)<12 or len(n)<8 or any(len({q.page for q in group})<2 for group in (p,n))):
        return {"status":"abstain","reason":"insufficient proxy windows",
                "positive_windows":len(p),"comparison_windows":len(n)}
    try:
        return learner(p,n)
    except ValueError as exc:
        return {"status":"abstain","reason":str(exc)}


def _threshold_model(kind,payload,threshold,tall_head_recovery):
    tuned=dict(payload,threshold=threshold)
    if kind=="attribute_pair":
        tuned["tall_head_recovery"]=tall_head_recovery
    return make_model(kind,tuned)


class ProjectLearningSession:
    """Sequential worker-owned study with bounded, cancellable page stages."""

    def __init__(self,pages,selected,settings,*,tall_head_recovery=False,source_indices=None):
        self.pages=tuple(Path(p) for p in pages)
        selected=list(selected)
        self.source_indices={i:i for i in selected} if source_indices is None else dict(source_indices)
        self.splits=split_confirmed_pages(selected,len(self.pages),source_indices=self.source_indices)
        self.settings=deepcopy(settings)
        self.tall_head_recovery=bool(tall_head_recovery)
        self.preflight={}
        self.snapshots={}
        self.hashes={}
        self.positive=[];self.pair_controls=[];self.prefix_controls=[]
        self.discovered={}
        self.layout_signatures={}
        self.layout_samples={}
        self.layout_groups=[]
        self.layout_assignments={}
        self.layout_discovery={}
        self.attempts=[]
        self.best=None
        self.holdout=[]
        self.phase="collecting"
        self.reason=None
        self.core=None
        self.cursor=0
        self.plan=tuple(self.tasks())

    def tasks(self):
        return ([("preflight",i) for i in sorted(i for group in self.splits.values() for i in group)]
                +[("sample",i) for i in self.splits["discovery"]]
                +[("discover",None)]
                +[("calibrate",i) for i in self.splits["calibration"]]
                +[("freeze",None)]
                +[("holdout",i) for i in self.splits["holdout"]]
                +[("finish",None)])

    def _core(self):
        if self.core is None:
            from ..bootstrap.worker import build_worker_services
            self.core=build_worker_services().processing._core
        return self.core

    def _preflight(self,index):
        page=self.pages[index]
        stamp=page_input_revision(page)
        path=pdic_path(page)
        raw=_pdic_bytes(path)
        if raw is None or not raw.strip():
            raise ValueError(f"{page.name} 缺少已保存的人工校对PDIC")
        if page_input_revision(page)!=stamp or pdic_path(page)!=path:
            raise RuntimeError(f"{page.name} 在样本核验期间改变")
        self.preflight[index]=(stamp,str(path),_sha(raw))

    @contextmanager
    def _read(self,index):
        page=self.pages[index]
        before=page_input_revision(page)
        path=pdic_path(page)
        pdic=_pdic_bytes(path)
        if pdic is None or not pdic.strip():
            raise ValueError(f"{page.name} 缺少已保存的人工校对PDIC")
        raw=page.read_bytes()
        source_hash,pdic_hash=_sha(raw),_sha(pdic)
        if self.preflight.get(index)!=(before,str(path),pdic_hash):
            raise RuntimeError(f"{page.name} 在初始样本核验后已改变")
        if source_hash in self.hashes and self.hashes[source_hash]!=index:
            raise ValueError("重复扫描图，不允许跨页重复样本")
        self.hashes[source_hash]=index
        revision={"index":index,"page":page.name,"image_sha256":source_hash,
                  "pdic_sha256":pdic_hash}
        previous=self.snapshots.get(index)
        if previous is not None and previous!=(revision,before,str(path)):
            raise RuntimeError(f"{page.name} 在学习期间已变更")
        with Image.open(io.BytesIO(raw)) as opened:
            if getattr(opened,"n_frames",1)!=1:
                raise ValueError(f"{page.name} 包含多个图像帧，请先明确选择单页")
            image=normalize_page_rgb(opened)
        try:
            entries=parse_pdic_bytes(path,pdic)
            if (not entries or len({(e.x,e.y) for e in entries})!=len(entries)
                    or any(not 0<=e.x<image.width or not 0<=e.y<image.height for e in entries)):
                raise ValueError(f"{page.name} 标注为空、重复或越界")
            sections=self._core().read_page_sections(page)
            yield image,entries,sections,revision
        finally:
            image.close()
        if (page_input_revision(page)!=before or pdic_path(page)!=path
                or _pdic_bytes(path)!=pdic):
            raise RuntimeError(f"{page.name} 的扫描图、Section或PDIC已变更")
        self.snapshots[index]=(revision,before,str(path))

    def source_page_index(self,index):
        return index

    def source_description(self):
        return {"kind":"live_project","reference_semantics":"Live user-confirmed saved PDIC; page-held-out agreement; review only."}

    def _samples(self,index):
        page_index=self.source_page_index(index)
        with self._read(index) as (image,entries,sections,rev):
            core=self._core()
            effective,geo,starts,widths=attribute_pair_geometry(
                image,self.settings,core=core,page_index=page_index)
            reference=float(effective.character_height)
            if not math.isfinite(reference) or reference<8:
                raise ValueError("无效行高")
            def allowed(x,y):
                return core.entry_allowed_by_page_template(x,y,image.size,effective,page_index)
            p,a,b=_collect_windows(image,entries,starts,widths,geo,reference,rev["page"],
                                   sections=sections,allowed=allowed)
            self.positive.extend(p);self.pair_controls.extend(a);self.prefix_controls.extend(b)
            self.layout_signatures[index]=layout_signature(image)
            self.layout_samples[index]=(p,a,b)

    def _discover(self):
        for kind,controls,learner in (
            ("attribute_pair",self.pair_controls,learn_attribute_pair),
            ("single_anchor",self.prefix_controls,learn_single_anchor)):
            result=_learn_visual_candidate(self.positive,controls,learner)
            self.discovered[kind]=result
            if result["status"]!="candidate":
                continue
            payload=result["config"] if kind=="attribute_pair" else result["profile"]
            for threshold in THRESHOLDS:
                model=_threshold_model(kind,payload,threshold,self.tall_head_recovery)
                self.attempts.append({"bundle":create_bundle([model]),"rows":[]})
        # Pairwise combinations of the same calibration thresholds. All
        # alternatives are fixed before accessing calibration pages.
        pair=[a for a in self.attempts if a["bundle"]["models"][0]["kind"]=="attribute_pair"]
        single=[a for a in self.attempts if a["bundle"]["models"][0]["kind"]=="single_anchor"]
        for a,b in zip(pair,single):
            self.attempts.append({"bundle":create_bundle(
                a["bundle"]["models"]+b["bundle"]["models"]),"rows":[]})
        self._discover_mixed()
        self.positive.clear();self.pair_controls.clear();self.prefix_controls.clear()
        self.layout_samples.clear()
        if not self.attempts:
            self.phase="abstain"
            self.reason="没有证据充分的视觉结构；保留原Profile"

    def _discover_mixed(self):
        """Learn bounded union bundles without introducing a persisted model kind.

        Each discovery group learns its own visual structures. All unions
        are scored across ALL calibration/holdout pages, never routed or
        selectively scored on the pages that favor their component models.
        """
        self.layout_groups=discover_layout_groups(self.layout_signatures)
        if not supported_mixture(self.layout_groups):
            return
        known={a["bundle"]["sha256"] for a in self.attempts}
        choices=[[] for _ in self.layout_groups]

        def add_union(selected,threshold):
            models={}
            for kind,payload in selected:
                model=_threshold_model(kind,payload,threshold,self.tall_head_recovery)
                models.setdefault(model["id"],model)
            if len(models)<2:
                return
            # Canonicalize model order across candidate combinations.
            bundle=create_bundle([models[mid] for mid in sorted(models)])
            if bundle["sha256"] not in known:
                known.add(bundle["sha256"])
                self.attempts.append({"bundle":bundle,"rows":[],"mixed_layout":True})

        for kind,offset,learner in (
            ("attribute_pair",1,learn_attribute_pair),
            ("single_anchor",2,learn_single_anchor)):
            evidence=[]
            for group_no,group in enumerate(self.layout_groups):
                p=[q for i in group for q in self.layout_samples[i][0]]
                n=[q for i in group for q in self.layout_samples[i][offset]]
                result=_learn_visual_candidate(p,n,learner)
                evidence.append({"pages":group,"result":result})
                if result["status"]=="candidate":
                    payload=result["config"] if kind=="attribute_pair" else result["profile"]
                    choices[group_no].append((kind,payload))
            self.layout_discovery[kind]=evidence
        # At most 2^3 combinations. Tune same-kind unions at the original
        # three thresholds; cross-kind unions use only the middle threshold.
        # All hypotheses are fixed before calibration begins.
        for selected in product(*choices):
            same_kind=len({kind for kind,_ in selected})==1
            for threshold in THRESHOLDS if same_kind else (THRESHOLDS[1],):
                add_union(selected,threshold)

    def _layout_covered(self,stage):
        assignments=[self.layout_assignments.get(i,{}) for i in self.splits[stage]]
        return (bool(self.layout_groups) and all(a.get("status")=="matched" for a in assignments)
                and {a["group"] for a in assignments}==set(range(len(self.layout_groups))))

    def _layout_evidence(self):
        return {"distance_threshold":LAYOUT_DISTANCE,"discovery_groups":self.layout_groups,
                "source_page_indices":{str(i):v for i,v in self.source_indices.items()},
                "discovery_signatures":{str(i):v for i,v in self.layout_signatures.items()},
                "assignments":{str(i):v for i,v in self.layout_assignments.items()},
                "group_learning":self.layout_discovery,
                "calibration_covered":self._layout_covered("calibration"),
                "holdout_covered":self._layout_covered("holdout"),
                "frozen_mixed_layout":bool(self.best and self.best.get("mixed_layout")),
                "semantics":"Exploratory coarse ink-distribution groups; not a production routing rule."}

    def _evaluate(self,index,attempts):
        with self._read(index) as (image,entries,sections,rev):
            self.layout_assignments[index]=classify_layout(
                layout_signature(image),self.layout_signatures,self.layout_groups)
            reports=review_adaptive_bundles(image,self.settings,
                [attempt["bundle"] for attempt in attempts],entries,
                core=self._core(),page_index=self.source_page_index(index),sections=sections)
            for attempt,report in zip(attempts,reports,strict=True):
                attempt["rows"].append(dict(rev,**_page_counts(report)))

    def step(self,task):
        action,index=task
        if self.cursor>=len(self.plan) or task!=self.plan[self.cursor]:
            raise RuntimeError("learning tasks must execute exactly once in the frozen order")
        if self.phase in ("abstain","complete"):
            self.cursor+=1
            return {"action":action,"index":index,"status":"skipped"}
        if action=="preflight":
            self._preflight(index)
        elif action=="sample":
            self._samples(index)
        elif action=="discover":
            self._discover()
        elif action=="calibrate":
            self._evaluate(index,self.attempts)
        elif action=="freeze":
            for attempt in self.attempts:
                attempt["summary"]=_totals(attempt["rows"])
            eligible=[a for a in self.attempts if _gate(a["summary"])
                      and (not a.get("mixed_layout") or self._layout_covered("calibration"))]
            if not eligible:
                self.phase="abstain";self.reason="校准集不足以推荐新模型"
            else:
                self.best=min(eligible,key=_rank)
                self.phase="frozen"
        elif action=="holdout":
            if self.phase!="frozen":
                raise RuntimeError("holdout before calibration freeze")
            attempt={"bundle":self.best["bundle"],"rows":self.holdout}
            self._evaluate(index,[attempt])
        elif action=="finish":
            if self.phase!="frozen":
                raise RuntimeError("study is not frozen")
            if set(self.snapshots)!=set(self.preflight) or len(self.holdout)!=len(self.splits["holdout"]):
                raise RuntimeError("incomplete page evidence")
            self.verify_sources()
            self.phase="complete"
        else:
            raise ValueError("unknown study stage")
        self.cursor+=1
        return {"action":action,"index":index,"status":self.phase}

    def verify_sources(self):
        for i,(stamp,path,pdic_hash) in self.preflight.items():
            page=self.pages[i]
            raw=_pdic_bytes(Path(path))
            if (page_input_revision(page)!=stamp or str(pdic_path(page))!=path
                    or raw is None or _sha(raw)!=pdic_hash):
                raise RuntimeError(f"{page.name} changed before study completion")

    def report(self,*,stopped=False,error=None):
        complete=(self.cursor==len(self.plan) and self.phase in ("abstain","complete")
                  and not stopped and error is None)
        holdout=_totals(self.holdout)
        recommended=None
        if (complete and self.phase=="complete" and _gate(holdout)
                and (not self.best.get("mixed_layout") or self._layout_covered("holdout"))):
            # Preserve the full evidence separately; the bundle points to the
            # immutable study content, not to claimed independent truth.
            source=self.source_description()
            evidence=digest({"splits":self.splits,"pages":self.holdout,
                             "snapshots":[v[0] for _,v in sorted(self.snapshots.items())],
                             "calibration":self.best["summary"],"model":self.best["bundle"],
                             "settings_sha256":digest(asdict(self.settings)),"source":source,
                             "minimum_page_agreement":{"precision":MIN_PAGE_PRECISION,"recall":MIN_PAGE_RECALL},
                             "layout_evidence":self._layout_evidence()})
            origin={"study_evidence_sha256":evidence,"evaluation":holdout,
                    "reference_semantics":source["reference_semantics"]}
            if source.get("archive_sha256"):
                origin["archive_sha256"]=source["archive_sha256"]
            recommended=create_bundle([make_model(m["kind"],m["payload"],origin=origin)
                                        for m in self.best["bundle"]["models"]])
        return {"format":"picture-capture-adaptive-live-study-v1",
                "complete":complete,"stopped":bool(stopped),"error":str(error) if error else None,
                "phase":self.phase,"reason":self.reason or (
                    "留出页未满足一致性或混合版式覆盖门槛" if complete and self.phase=="complete" and recommended is None else None),
                "splits":self.splits,
                "split_source_parity":parity_counts(self.splits,self.source_indices),
                "minimum_page_agreement":{"precision":MIN_PAGE_PRECISION,"recall":MIN_PAGE_RECALL},
                "completed_tasks":self.cursor,"planned_tasks":len(self.plan),
                "settings_sha256":digest(asdict(self.settings)),
                "source":self.source_description(),
                "snapshots":[v[0] for _,v in sorted(self.snapshots.items())],
                "discovery":self.discovered,"calibration_attempts":self.attempts,
                "layout_evidence":self._layout_evidence(),
                "frozen_bundle":self.best["bundle"] if self.best else None,
                "holdout_pages":self.holdout,"holdout_summary":holdout,
                "recommended_bundle":recommended,
                "reference_semantics":"User-confirmed saved PDIC, proxy body controls, no semantic ground truth",
                "publication_authorized":False}
