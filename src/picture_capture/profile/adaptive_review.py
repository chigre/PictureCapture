"""Read-only execution of a typed adaptive Profile bundle on one page.

Models have independent status records. Ambiguous groups retain every
observation; a rule can flag an existing annotation but never remove it.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
import math

from ..ordinary.attribute_pair_workflow import propose_attribute_pair_entries
from ..ordinary.attribute_pair_audit import compare_attribute_proposals
from .adaptive_bundle import create_bundle
from .adaptive_single_anchor import match_single_anchor
from .adaptive_row_features import row_witnesses, rule_matches


def fuse_observations(observations, *, tolerance):
    """Merge only compact, cross-model, same-lane observations.

    Connected clusters with competing hits from one model or a span larger
    than the tolerance remain ambiguous; transitive proximity is not proof
    of one entry. Scores from different model families are not comparable.
    """
    if type(tolerance) is not int or tolerance<0:
        raise ValueError("invalid fusion tolerance")
    ordered=sorted(observations,key=lambda r:(r["column"],r["y"],r["model_id"],r["kind"]))
    clusters=[]
    for row in ordered:
        if (clusters and row["column"]==clusters[-1][-1]["column"]
                and row["y"]-clusters[-1][-1]["y"]<=tolerance):
            clusters[-1].append(row)
        else:
            clusters.append([row])
    groups=[]
    for members in clusters:
        span=members[-1]["y"]-members[0]["y"]
        models={r["model_id"] for r in members}
        ambiguous=(span>tolerance or len(models)!=len(members))
        # Use an actual proposed coordinate, not a synthesized average.
        representative=members[(len(members)-1)//2]
        all_safe=all(r["separator_y"] is not None for r in members)
        safe_y=None
        if all_safe and not ambiguous:
            values=[r["separator_y"] for r in members]
            if max(values)-min(values)<=tolerance:
                safe_y=representative["separator_y"]
        groups.append({"column":representative["column"],"x":representative["x"],
                       "y":representative["y"],"separator_y":safe_y,
                       "status":"ambiguous" if ambiguous else (
                           "corroborated" if len(models)>1 else "single_witness"),
                       "span_px":span,"members":members,
                       "publication_authorized":False})
    return groups


def _geometry(image, settings, core, page_index):
    effective=core.effective_page_settings(settings,image.size,page_index)
    if (effective.layout_transform!="identity" or effective.layout_columns_policy!="fixed"
            or effective.layout_writing_mode!="horizontal-tb"
            or effective.layout_text_direction!="ltr" or effective.follow_column_deformation):
        raise ValueError("adaptive review currently requires straight fixed horizontal LTR lanes")
    geo=core.derive_geometry(image,effective)
    starts=[int(x) for x in geo.column_starts]
    widths=[min(int(effective.column_width),int(w)) for w in geo.column_widths]
    if (not starts or len(starts)!=len(widths) or any(
        w<=0 or x<0 or x+w>image.width for x,w in zip(starts,widths))
        or any(x+w>n for x,w,n in zip(starts,widths,starts[1:]))):
        raise ValueError("invalid adaptive review lanes")
    return effective,geo,starts,widths


def _review_adaptive_page(image, settings, bundle, existing, *, core,
                          page_index, sections, geometry=None, cache=None):
    checked=create_bundle(bundle["models"])
    if bundle!=checked:
        raise ValueError("adaptive bundle content mismatch")
    effective,geo,starts,widths=(geometry if geometry is not None else
                                _geometry(image,settings,core,page_index))
    reference=float(effective.character_height)
    if not math.isfinite(reference) or reference<8:
        raise ValueError("invalid row height reference")
    tolerance=max(8,round(reference*.5))
    # Fusion is tighter than evaluation against existing markers.
    fusion_tolerance=max(2,round(reference*.20))
    existing=list(existing)
    observations=[];model_status=[];flags=[];excluded=[]
    witnesses={}
    def allowed(x,y):
        return (geo.top<=y<geo.bottom
                and core.entry_allowed_by_page_template(x,y,image.size,effective,page_index)
                and (not sections or core.v_is_inside_sections(y,sections,geo.top,geo.bottom)))

    for model in checked["models"]:
        kind,payload,mid=model["kind"],model["payload"],model["id"]
        # Only visual-model outputs may be reused, inside one immutable
        # page evaluation. Fusion and comparisons remain bundle-specific.
        if cache is not None and mid in cache:
            state,local,local_flags,local_excluded=deepcopy(cache[mid])
            observations.extend(local);flags.extend(local_flags);excluded.extend(local_excluded)
            model_status.append(state)
            continue
        state={"id":mid,"kind":kind,"status":"ok","count":0}
        local=[];local_flags=[];local_excluded=[]
        try:
            if kind=="row_review":
                # Raw source witnesses, including masked projects; this is
                # advisory only and not equivalent to masked engine inputs.
                for index,e in enumerate(existing):
                    if index not in witnesses:
                        col=min(range(len(starts)),key=lambda c:abs(e.x-starts[c]))
                        if abs(e.x-starts[col])>max(12,.10*widths[col]) or not allowed(e.x,e.y):
                            witnesses[index]=None
                        else:
                            witnesses[index]=row_witnesses(image,left=starts[col],width=widths[col],
                                                            y=int(e.y),reference=reference)
                    evidence=witnesses[index]
                    if rule_matches(evidence,payload["rule"]):
                        local_flags.append({"existing_index":index,"x":int(e.x),"y":int(e.y),
                                            "word":str(e.word or ""),"model_id":mid,
                                            "rule":payload["rule"],"features":evidence,
                                            "action":"review_preserve"})
                state["count"]=len(local_flags)
                state["unavailable_witnesses"]=sum(v is None for v in witnesses.values())
            elif effective.layout_mask_illustrations:
                state.update(status="unsupported",reason="visual anchors do not support illustration masks")
            elif kind=="attribute_pair":
                _,_,report=propose_attribute_pair_entries(
                    image,settings,payload,core=core,page_index=page_index,sections=sections)
                if report["starts"]!=starts or report["widths"]!=widths:
                    raise RuntimeError("geometry changed during model evaluation")
                blocked={(r["hit"]["column"],r["hit"]["y"]) for r in report["excluded"]}
                review={(r["hit"]["column"],r["hit"]["y"]) for r in report["review"]}
                for p in report["proposals"]:
                    h=p["hit"];key=(h["column"],h["y"])
                    item={"model_id":mid,"kind":kind,"column":h["column"],"x":h["x"],
                          "y":h["y"],"separator_y":None if key in review else p["separator_y"],
                          "evidence":p}
                    (local_excluded if key in blocked else local).append(item)
                state["count"]=len(local)
            else:
                for hit in match_single_anchor(image,starts,widths,payload,
                                               top=int(geo.top),bottom=int(geo.bottom)):
                    item={"model_id":mid,"kind":kind,"column":hit.column,"x":hit.x,
                          "y":hit.y,"separator_y":None,"evidence":asdict(hit)}
                    (local if allowed(hit.x,hit.y) else local_excluded).append(item)
                state["count"]=len(local)
        except (ValueError,TypeError,KeyError,RuntimeError,OverflowError) as exc:
            state.update(status="error",reason=str(exc),count=0)
        else:
            observations.extend(local);flags.extend(local_flags);excluded.extend(local_excluded)
            if cache is not None and kind in ("attribute_pair","single_anchor") and state["status"]=="ok":
                cache[mid]=deepcopy((state,local,local_flags,local_excluded))
        model_status.append(state)
    groups=fuse_observations(observations,tolerance=fusion_tolerance)
    # Only nonambiguous observations enter the ordered comparison. The
    # ambiguous set stays visible and never authorizes a missing-line claim.
    proposals=[]
    for index,g in enumerate(groups):
        if g["status"]=="ambiguous":
            continue
        proposals.append({"hit":{"column":g["column"],"x":g["x"],"y":g["y"]},
                          "separator_y":g["separator_y"],"group_index":index})
    report={"starts":starts,"widths":widths,"proposals":proposals,
            "excluded":[],"review":[p for p in proposals if p["separator_y"] is None]}
    comparison=compare_attribute_proposals(report,existing,tolerance=tolerance)
    return {"format":"picture-capture-adaptive-page-review-v1","bundle_sha256":checked["sha256"],
            "complete":all(s["status"]=="ok" for s in model_status),
            "models":model_status,"groups":groups,"excluded":excluded,"row_flags":flags,
            "comparison":comparison,"fusion_tolerance_px":fusion_tolerance,
            "comparison_is_partial":any(s["status"]!="ok" for s in model_status)
                or any(g["status"]=="ambiguous" for g in groups),
            "publication_authorized":False}


def review_adaptive_page(image, settings, bundle, existing, *, core,
                         page_index=0, sections=None):
    """Independent single-bundle review, with no persistent model cache."""
    return _review_adaptive_page(image,settings,bundle,existing,core=core,
                                 page_index=page_index,sections=sections)


def review_adaptive_bundles(image, settings, bundles, existing, *, core,
                            page_index=0, sections=None):
    """Share successful visual observations only across bundles on this page.

    Content IDs bind the model payload, including threshold. No cached value
    survives this call. Separate copies prevent cross-bundle report mutation.
    """
    existing=list(existing)
    bundles=list(bundles)
    if not bundles:
        return []
    geometry=_geometry(image,settings,core,page_index)
    cache={}
    return [_review_adaptive_page(image,settings,bundle,existing,core=core,
                                  page_index=page_index,sections=sections,
                                  geometry=geometry,cache=cache)
            for bundle in bundles]
