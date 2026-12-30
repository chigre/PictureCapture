"""Coarse, label-independent visual layout evidence for adaptive learning."""
from __future__ import annotations

import numpy as np
from PIL import Image

LAYOUT_DISTANCE = .25
MAX_GROUPS = 3
MIN_GROUP_PAGES = 2


def layout_signature(image):
    """Normalized ink distribution; no OCR, filename or annotation features.

    Trim a fixed small border to reduce scanner-edge effects. Projection
    distributions describe coarse structure, not semantic page classes.
    """
    w, h = image.size
    with image.crop((w//20, h//20, w-w//20, h-h//20)) as crop, crop.convert("L") as gray:
        with gray.resize((96, 128), Image.Resampling.BOX) as reduced:
            ink = 1. - np.asarray(reduced, dtype=np.float64)/255.
    total = float(ink.sum())
    x = ink.reshape(128, 12, 8).sum(axis=(0, 2))
    y = ink.reshape(16, 8, 96).sum(axis=(1, 2))
    return {"density": float(ink.mean()),
            "x": (x/max(total, 1e-12)).tolist(),
            "y": (y/max(total, 1e-12)).tolist()}


def layout_distance(a, b):
    """Bounded distance; horizontal structure has the strongest influence."""
    dx = sum(abs(x-y) for x,y in zip(a["x"],b["x"],strict=True))/2
    dy = sum(abs(x-y) for x,y in zip(a["y"],b["y"],strict=True))/2
    density = abs(a["density"]-b["density"])/max(.05,a["density"],b["density"])
    return float(max(dx, .5*dy, .5*density))


def discover_layout_groups(signatures, *, tolerance=LAYOUT_DISTANCE):
    """Deterministic complete-link grouping on discovery pages only.

    Every pair within a group must satisfy the distance limit. A chain of
    intermediate pages cannot join arbitrarily different endpoint layouts.
    """
    groups = []
    for index in sorted(signatures):
        distances = [max(layout_distance(signatures[index],signatures[i]) for i in group)
                     for group in groups]
        eligible = [j for j,d in enumerate(distances) if d <= tolerance]
        if eligible:
            groups[min(eligible,key=lambda j:(distances[j],j))].append(index)
        else:
            groups.append([index])
    return groups


def classify_layout(signature, signatures, groups, *, tolerance=LAYOUT_DISTANCE):
    """Describe coverage against frozen discovery groups, without refitting."""
    distances = [max(layout_distance(signature,signatures[i]) for i in group)
                 for group in groups]
    if not distances:
        return {"group": None, "distance": None, "status": "unseen"}
    nearest = min(range(len(groups)),key=lambda j:(distances[j],j))
    compatible = [j for j,d in enumerate(distances) if d <= tolerance]
    return {"group": nearest if len(compatible)==1 else None,
            "distance": distances[nearest],
            "status": "matched" if len(compatible)==1 else (
                "ambiguous" if compatible else "unseen")}


def supported_mixture(groups):
    """Limit exploratory model combinations and require multi-page support."""
    return 2 <= len(groups) <= MAX_GROUPS and all(len(g)>=MIN_GROUP_PAGES for g in groups)
