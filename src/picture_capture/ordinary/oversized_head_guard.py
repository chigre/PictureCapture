"""Remove duplicate ordinary separators that fall *inside* oversized CJK heads.

The Layout row detector can split one very large ideograph into several row
roles.  A connected, tall ink component at the left-side headword lane is a
stronger physical constraint: only its top can start an entry.  This is a
conservative veto of duplicate candidates, not a headword generator.
"""
from __future__ import annotations

from PIL import Image, ImageFilter
import numpy as np


def _tall_head_components(image: Image.Image, left: int, right: int, pitch: float):
    from ..illustration.detection import _rle_components

    x0 = max(0, int(left + max(8, round(pitch))))
    x1 = min(image.width, int(min(right, left + max(130, round(7.7 * pitch)))))
    if x1 - x0 < 30:
        return []
    crop = image.crop((x0, 0, x1, image.height)).convert("L")
    try:
        ink = np.asarray(crop, dtype=np.uint8) < 155
        bitmap = Image.fromarray((ink.astype(np.uint8) * 255), "L")
        try:
            linked = np.asarray(bitmap.filter(ImageFilter.MaxFilter(3))) > 0
        finally:
            bitmap.close()
    finally:
        crop.close()
    heads = []
    for a, top, b, bottom, _area in _rle_components(linked):
        width, height = b - a, bottom - top
        if (height >= 2.3 * pitch and width >= 1.9 * pitch
                and a + x0 <= left + 4.5 * pitch
                and width <= height * 1.8):
            heads.append((top, bottom))
    return heads


def _has_isolated_cap(image, left, right, upper, lower, pitch):
    """Recognize a detached top radical over the rest of one display head.

    Two close baselines alone are insufficient. The upper strip must contain
    only one wide radical, aligned with ink just below the split, with the
    definition starting beside the lower part of the glyph.
    """
    gap = lower - upper
    if not .28 * pitch <= gap <= .68 * pitch or upper < 0:
        return False
    end = min(right, image.width, left + round(8 * pitch))
    bottom = min(image.height, lower + round(pitch))
    if end - left < 6 * pitch or bottom - lower < .9 * pitch:
        return False
    with image.crop((left, upper, end, bottom)) as patch:
        ink = np.asarray(patch.convert("L")) < 155
    cap = ink[:gap]
    xs = np.flatnonzero(cap.any(axis=0))
    if not xs.size or xs[0] > pitch or not 1.5 * pitch <= np.ptp(xs) <= 3 * pitch:
        return False
    if cap.sum(axis=1).max() < 1.15 * pitch:
        return False
    # Ink on both sides of the split at the same X positions.
    edge = max(2, round(.20 * pitch))
    above = cap[-edge:].any(axis=0)
    below = ink[gap:gap + edge].any(axis=0)
    if (above & below).sum() < .12 * pitch:
        return False
    base = ink[gap:, xs[0]:xs[-1] + 1]
    text = ink[gap:, xs[-1] + round(.35 * pitch):]
    return (base.any(axis=1).sum() >= .65 * pitch
            and text.any(axis=0).sum() >= .50 * pitch)


def suppress_oversized_head_fragment_entries(
    entries, image: Image.Image, column_starts, column_widths, line_height: float,
):
    """Keep each oversized glyph's earliest candidate, never infer new lines.

    A candidate is removed only when it lies in a tall connected headword
    already represented by another entry near the component's upper edge.
    This cannot remove a lone candidate, and is not applied to OCR modes.
    """
    pitch = float(line_height)
    if pitch < 8 or len(entries) < 3:
        return list(entries)
    groups = [[] for _ in column_starts]
    for entry in entries:
        if not groups:
            return list(entries)
        index = min(range(len(column_starts)), key=lambda i: abs(entry.x - column_starts[i]))
        groups[index].append(entry)

    removed = set()
    for index, group in enumerate(groups):
        ordered = sorted(group, key=lambda item: item.y)
        if len(ordered) < 2 or not any(
            b.y - a.y < 1.6 * pitch for a, b in zip(ordered, ordered[1:])
        ):
            continue
        left = int(column_starts[index])
        right = left + int(column_widths[index])
        for upper, lower in zip(ordered, ordered[1:]):
            if (id(upper) not in removed
                    and all("ordinary_layout_role" in str(getattr(item, "ocr_source", ""))
                            and not getattr(item, "ocr_oversized_cjk", False) for item in (upper, lower))
                    and _has_isolated_cap(image, left, right, upper.y, lower.y, pitch)):
                removed.add(id(lower))
        for top, bottom in _tall_head_components(image, left, right, pitch):
            within = [
                item for item in ordered
                if top - .7 * pitch <= item.y <= bottom + .3 * pitch
            ]
            anchored = [item for item in within if abs(item.y - top) <= .75 * pitch]
            if len(within) < 2 or not anchored:
                continue
            keep = min(anchored, key=lambda item: abs(item.y - top))
            for item in within:
                if item is not keep:
                    removed.add(id(item))
    return [entry for entry in entries if id(entry) not in removed]
