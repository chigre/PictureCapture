"""Paired project-cluster summaries for a completed page sensitivity study.

Exploratory percentile intervals, not significance tests or automatic selection.
Resampling preserves all pages within each project and both configurations.
"""
from collections import defaultdict
import math
import random

METRICS = ("precision", "recall", "f1")
COUNTS = ("tp", "fp", "fn")
DRAWS = 2000
SEED = 67144
MIN_PROJECTS = 5


def _metrics(counts):
    tp, fp, fn = counts
    return {
        "precision": tp/(tp+fp) if tp+fp else None,
        "recall": tp/(tp+fn) if tp+fn else None,
        "f1": 2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,
    }


def _sum(vectors):
    out = [0, 0, 0]
    for vector in vectors:
        for i, value in enumerate(vector):
            out[i] += value
    return out


def _delta(a, b):
    base, variant = _metrics(a), _metrics(b)
    return {key: variant[key]-base[key] if base[key] is not None and
            variant[key] is not None else None for key in METRICS}


def _percentile(values, p):
    values = sorted(values)
    offset = (len(values)-1)*p
    lo, hi = math.floor(offset), math.ceil(offset)
    return values[lo] + (values[hi]-values[lo])*(offset-lo)


def _cluster_summary(group):
    grouped = defaultdict(list)
    for base, variant in group:
        grouped[base["project"]].append((base, variant))
    names = sorted(grouped)
    projects = []
    for name in names:
        rows = grouped[name]
        a = _sum([base[k] for k in COUNTS] for base, _ in rows)
        b = _sum([variant[k] for k in COUNTS] for _, variant in rows)
        projects.append({"project": name, "pages": len(rows),
                         "baseline_counts": a, "variant_counts": b,
                         "delta": _delta(a, b)})
    a = _sum(p["baseline_counts"] for p in projects)
    b = _sum(p["variant_counts"] for p in projects)
    point = _delta(a, b)
    draws = {k: [] for k in METRICS}
    if len(projects) >= MIN_PROJECTS:
        rng = random.Random(SEED)
        for _ in range(DRAWS):
            selected = [projects[rng.randrange(len(projects))] for _ in projects]
            delta = _delta(_sum(p["baseline_counts"] for p in selected),
                           _sum(p["variant_counts"] for p in selected))
            for k, v in delta.items():
                if v is not None:
                    draws[k].append(v)
    intervals = {}
    for k in METRICS:
        n = len(draws[k])
        # Do not condition a CI on a substantial fraction of undefined draws.
        status = ("insufficient_projects" if len(projects) < MIN_PROJECTS else
                  "undefined_point" if point[k] is None else
                  "too_many_undefined_draws" if n < .95*DRAWS else
                  "exploratory_percentile")
        intervals[k] = {
            "point": point[k], "status": status, "valid_draws": n,
            "interval_95": [_percentile(draws[k], .025), _percentile(draws[k], .975)]
                           if status == "exploratory_percentile" else None,
        }
    return {"pages": len(group), "projects": len(projects),
            "baseline": _metrics(a), "variant": _metrics(b),
            "delta_counts": dict(zip(COUNTS, (y-x for x,y in zip(a,b)))),
            "paired_deltas": intervals, "project_details": projects}


def summarize(evaluation):
    pages = evaluation["pages"]
    index = {}
    for row in pages:
        key = (row["project"], row["page"], row["config"])
        if key in index:
            raise ValueError("duplicate paired evaluation key")
        if any(type(row[k]) is not int or row[k] < 0 for k in COUNTS):
            raise ValueError("invalid detection count")
        index[key] = row
    baseline = {key[:2]: row for key,row in index.items() if key[2] == "baseline"}
    if not baseline:
        raise ValueError("paired project report requires baseline")
    groups = []
    for config in sorted({key[2] for key in index} - {"baseline"}):
        variant = {key[:2]:row for key,row in index.items() if key[2] == config}
        if set(variant) != set(baseline):
            raise ValueError("unbalanced paired project coverage")
        pairs = []
        for key, a in sorted(baseline.items()):
            b = variant[key]
            if (a["split"], a["stratum"]) != (b["split"], b["stratum"]):
                raise ValueError("paired split/stratum mismatch")
            pairs.append((a,b))
        for split in ("development", "validation"):
            subset = [p for p in pairs if p[0]["split"] == split]
            for stratum in [None] + sorted({p[0]["stratum"] for p in subset}):
                group = subset if stratum is None else [p for p in subset if p[0]["stratum"] == stratum]
                if group:
                    groups.append({"config":config, "split":split, "stratum":stratum,
                                   **_cluster_summary(group)})
    return {"format":"picture-capture-paired-project-effects-v1",
            "bootstrap":{"resamples":DRAWS,"seed":SEED,"minimum_projects":MIN_PROJECTS,
                         "method":"paired project-cluster percentile; pooled marker counts"},
            "groups":groups,
            "limitations":[
                "Exploratory paired differences, not causal effects, tests, or adjusted inference.",
                "Five projects is a reporting floor, not a sample-size adequacy claim.",
                "Projects must be independently sampled; correlated editions undermine intervals.",
                "Strata and configurations are multiple comparisons. No automatic ranking or selection.",
                "Single-run variability not estimated; identical-input differences are reproducibility warnings.",
                "Blank/no-prediction denominators stay undefined, not zero or one.",
            ]}
