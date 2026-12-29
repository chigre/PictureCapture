"""Typed, content-addressed, review-only adaptive Profile model bundles.

The digest detects accidental changes, not authorship or semantic validity.
A bundle cannot enable drawing or deletion. Its model registry is deliberately
small and declarative; imported JSON never executes code.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import re

from ..ordinary.attribute_pair_config import validated_import
from .adaptive_row_features import FEATURE_NAMES
from .adaptive_single_anchor import validate_single_anchor

FORMAT = "picture-capture-adaptive-bundle-v1"
MAX_MODELS = 8
MAX_BYTES = 262144
KINDS = ("attribute_pair", "single_anchor", "row_review")
_SHA = re.compile(r"[0-9a-f]{64}")


def _unique_object(pairs):
    result = {}
    for name,value in pairs:
        if name in result:
            raise ValueError("duplicate JSON key: "+name)
        result[name]=value
    return result


def _bad_constant(value):
    raise ValueError("non-finite JSON number: "+value)


def strict_json(raw, *, limit=MAX_BYTES):
    if len(raw)>limit:
        raise ValueError("adaptive JSON exceeds size limit")
    return json.loads(raw,object_pairs_hook=_unique_object,parse_constant=_bad_constant)


def canonical_bytes(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,
                      separators=(",",":"),allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def validate_review_rule(rule):
    if not isinstance(rule,list) or not 1<=len(rule)<=4:
        raise ValueError("review rules require one to four conjunctive terms")
    seen=set()
    for term in rule:
        if not isinstance(term,dict) or set(term)!={"feature","op","threshold"}:
            raise ValueError("invalid review term")
        name=term["feature"]
        if name not in FEATURE_NAMES or name in seen or term["op"] not in ("lt","gt"):
            raise ValueError("unsupported or duplicate review witness")
        seen.add(name)
        value=term["threshold"]
        if (type(value) not in (int,float) or not math.isfinite(value)
                or abs(value)>1e6):
            raise ValueError("invalid review threshold")
    return rule


def validate_payload(kind,payload):
    if not isinstance(payload,dict):
        raise ValueError("model payload must be an object")
    if kind=="attribute_pair":
        if set(payload)-{"version","enabled","threshold","profile","tall_head_recovery"}:
            raise ValueError("unknown paired model option")
        if payload.get("enabled") is not False:
            raise ValueError("bundle paired model must remain disabled")
        validated_import(canonical_bytes(payload))
    elif kind=="single_anchor":
        validate_single_anchor(payload)
    elif kind=="row_review":
        if set(payload)!={"rule"}:
            raise ValueError("invalid row-review payload")
        validate_review_rule(payload["rule"])
    else:
        raise ValueError("unknown adaptive model kind")
    return payload


def make_model(kind,payload,*,origin=None):
    payload=deepcopy(validate_payload(kind,payload))
    origin={} if origin is None else deepcopy(origin)
    if not isinstance(origin,dict) or set(origin)-{
        "report_sha256","archive_sha256","study_evidence_sha256","evaluation","reference_semantics",
    }:
        raise ValueError("invalid model provenance")
    for key in ("report_sha256","archive_sha256","study_evidence_sha256"):
        if key in origin and (not isinstance(origin[key],str) or not _SHA.fullmatch(origin[key])):
            raise ValueError("invalid provenance digest")
    if "reference_semantics" in origin and (
        not isinstance(origin["reference_semantics"],str) or len(origin["reference_semantics"])>500):
        raise ValueError("invalid reference description")
    if "evaluation" in origin:
        stats=origin["evaluation"]
        if (not isinstance(stats,dict) or len(stats)>20 or any(
                not isinstance(k,str) or len(k)>64 or type(v) not in (int,float)
                or not math.isfinite(v) or v<0 for k,v in stats.items())):
            raise ValueError("invalid evaluation summary")
    return {"id":kind+":"+digest(payload),"kind":kind,"payload":payload,"origin":origin}


def create_bundle(models):
    models=list(models)
    if not 1<=len(models)<=MAX_MODELS:
        raise ValueError("invalid model count")
    checked=[]
    for model in models:
        if not isinstance(model,dict) or set(model)!={"id","kind","payload","origin"}:
            raise ValueError("invalid model record")
        expected=make_model(model["kind"],model["payload"],origin=model["origin"])
        if model!=expected:
            raise ValueError("model content identity mismatch")
        checked.append(expected)
    if len({m["id"] for m in checked})!=len(checked):
        raise ValueError("duplicate model identity")
    value={"format":FORMAT,"mode":"review_only","models":checked}
    return dict(value,sha256=digest(value))


def read_bundle(raw):
    value=strict_json(raw)
    if (not isinstance(value,dict) or set(value)!={"format","mode","models","sha256"}
            or value["format"]!=FORMAT or value["mode"]!="review_only"):
        raise ValueError("invalid or non-review adaptive bundle")
    expected=create_bundle(value["models"])
    if value!=expected:
        raise ValueError("adaptive bundle digest mismatch")
    return expected
