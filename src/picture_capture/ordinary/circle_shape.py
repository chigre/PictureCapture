"""Independent grayscale shape checks for small markers on mixed pages."""
from __future__ import annotations

import numpy as np

Box = tuple[int, int, int, int]
Marker = tuple[int, int, int, int, str]


def _disk(ink: np.ndarray, pitch: float, peers: int) -> bool:
    """Integrate the edge pixels of a disk, including the antialiased fringe."""
    area = ink.sum()
    if area <= 0:
        return False
    radius = np.sqrt(area / np.pi)
    if not .25 * pitch <= radius <= .35 * pitch:
        return False
    y, x = np.indices(ink.shape)
    x = x - (ink * x).sum() / area
    y = y - (ink * y).sum() / area
    xx, yy = (ink * x * x).sum(), (ink * y * y).sum()
    if not .83 * yy <= xx <= 1.2 * yy or abs((ink * x * y).sum()) > .08 * np.sqrt(xx * yy):
        return False
    r = np.hypot(x, y)
    center = ink[r < .55 * radius]
    if not center.size or center.min() < .85 or ink[r < .9 * radius].mean() < .85:
        return False
    error = np.abs(ink - np.clip(radius + .5 - r, 0, 1)).sum() / area
    if error <= .11:
        return True
    # A light vertical scratch can cut through one side. Accept only
    # with intact dark center, printed edge and repeated local disks.
    if peers < 3 or error > .24 or ink[r < .9 * radius].min() < .25:
        return False
    return bool(ink[r > radius * 1.2].sum() < .02 * area)


def _annulus(ink: np.ndarray, pitch: float) -> bool:
    """Fit the center of a printed ring without assuming uniform stroke weight."""
    area = ink.sum()
    if area <= 0:
        return False
    y, x = np.indices(ink.shape)
    # Weighted circle fit x²+y² = 2cx*x + 2cy*y + constant.
    # The ink centroid alone drifts towards the dark side of a faint rim.
    design = np.stack((x, y, np.ones_like(x)), axis=-1).reshape(-1, 3)
    a, b, _ = np.linalg.lstsq(
        design * ink.reshape(-1, 1), ((x * x + y * y) * ink).ravel(), rcond=None,
    )[0]
    x, y = x - a / 2, y - b / 2
    r = np.hypot(x, y)
    radius = (r * ink).sum() / area
    if not .28 * pitch <= radius <= .36 * pitch:
        return False
    width = area / (2 * np.pi * radius)
    center = ink[r < .55 * radius]
    if not .9 <= width <= 1.85 or not center.size or center.max() > .10:
        return False
    expected = np.clip((width + 1) / 2 - abs(r - radius), 0, 1)
    if np.abs(ink - expected).sum() > .49 * area:
        return False
    # Inspect the whole circumference. A white opening wider than a
    # pixel pair cannot be explained by a subpixel offset.
    rim = (abs(r - radius) <= 1.25) & (ink >= .25)
    angles = np.sort(np.arctan2(y[rim], x[rim]))
    return bool(len(angles) >= 16 and np.diff(angles, append=angles[0] + 2 * np.pi).max() * radius < 2)


def sampled_peers(
    gray: np.ndarray, pitch: float, strong: list[Marker], boxes: list[Box],
) -> list[Marker]:
    """Verify isolated candidates independently of the binary circle test.

    Require a real column anchor. On a sparse lane only a consistent group
    of printed rings can complete the quorum. Never retry unrelated text
    fragments with a lower cutoff over the whole page.
    """
    if not strong or not boxes or not 10 <= pitch <= 20:
        return []
    lane = float(np.median([x for x, *_ in strong]))
    filled = sum(kind == "filled" for *_, kind in strong)
    found = []
    for x, y, w, h in boxes:
        if (abs(x - lane) > max(2, .14 * pitch) or abs(w - h) > 2
                or min(w, h) < .45 * pitch or max(w, h) > .84 * pitch
                or x < 1 or y < 1 or y + h >= len(gray) or x + w >= gray.shape[1]):
            continue
        patch = gray[y-1:y+h+1, x-1:x+w+1]
        if np.count_nonzero((patch > 20) & (patch < 220)) < min(w, h):
            continue
        ink = (255. - patch) / 255.
        if patch[h//2 + 1, w//2 + 1] < 80:
            if len(strong) >= 5 and _disk(ink, pitch, filled):
                found.append((x, y, w, h, "filled"))
        elif min(w, h) >= .55 * pitch and _annulus(ink, pitch):
            found.append((x, y, w, h, "open"))
    if len(strong) < 3:
        rings = [v for v in strong + found if v[-1] == "open"]
        if len(rings) < 3 or max(r[0] for r in rings) - min(r[0] for r in rings) > 2:
            return []
        starts = sorted(r[1] for r in rings)
        if any(b - a < .8 * pitch for a, b in zip(starts, starts[1:])):
            return []
        if any(max(r[k] for r in rings) - min(r[k] for r in rings) > 1 for k in (2, 3)):
            return []
    return found
