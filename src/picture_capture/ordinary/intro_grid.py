"""Recognize paired introductory tables above a full-width caption."""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from ..models import Entry
from .visual import _runs


def _grid_rules(ink: np.ndarray, scale: float) -> list[int]:
    """Four long thin horizontal rules and repeated interior cell dividers."""
    width = ink.shape[1]
    if width < 10 * scale:
        return []
    rules = [(a, b) for a, b in _runs(ink.mean(axis=1) >= .82)
             if b - a <= .3 * scale]
    if len(rules) < 4:
        return []
    rules = rules[:4]
    if any(not scale <= b[0] - a[1] <= 6 * scale for a, b in zip(rules, rules[1:])):
        return []
    # Ignore the outer frame. Require ink spanning both lower rows, so
    # aligned text baselines and pairs of underlines cannot qualify.
    side = round(scale)
    cells = ink[rules[1][1]:rules[-1][0], side:-side]
    verticals = [(a, b) for a, b in _runs(cells.mean(axis=0) >= .75)
                 if b - a <= .3 * scale]
    if len(verticals) < 3 or verticals[-1][0] - verticals[0][1] < .4 * width:
        return []
    return [a for a, _ in rules]


def _caption_end(ink: np.ndarray, start: int, gap: tuple[int, int], scale: float) -> int | None:
    """Require aligned print through the gutter followed by a page-wide gap."""
    left, right = gap
    body = ink[start:]
    active = body.sum(axis=1) >= max(3, round(.25 * scale))
    for a, b in _runs(~active):
        if a > 10 * scale:
            break
        if b - a < scale:
            continue
        if a < 2 * scale or b == len(body):
            return None
        bridge = body[:a, left:right]
        crossed = 0
        for top, bottom in _runs(active[:a]):
            if bottom - top < .45 * scale:
                continue
            if (bridge[top:bottom].any(axis=0).sum() >= .45 * (right - left)
                    and body[top:bottom, :left].any(axis=0).sum() >= .5 * left
                    and body[top:bottom, right:].any(axis=0).sum() >= .5 * (body.shape[1] - right)):
                crossed += 1
        return start + a if crossed >= 2 else None
    return None


def suppress_intro_grid(
    image: Image.Image, layout: Any, entries: list[Entry],
) -> tuple[list[Entry], list[dict[str, int | str]]]:
    """Veto automatic layout roles only inside a confirmed introductory block."""
    columns = layout.columns
    scale = float(getattr(layout, "ordinary_line_height", 0) or 0)
    if len(columns) != 2 or scale < 10 or layout.transform.kind != "identity":
        return entries, []
    first, second = columns
    x0, x1 = int(first.left), int(second.right)
    top = int(layout.body_top)
    if (x0 < 0 or x1 > image.width or not x0 < first.right < second.left < x1
            or not .5 * scale <= second.left - first.right <= 5 * scale):
        return entries, []
    if any(sum(e.x == c.left and abs(e.y - top) <= 12 * scale for e in entries) < 4
           for c in columns):
        return entries, []
    y0 = max(0, top - round(2 * scale))
    y1 = min(image.height, int(layout.body_bottom), top + round(26 * scale))
    if y1 - y0 < 10 * scale:
        return entries, []
    with image.crop((x0, y0, x1, y1)) as region:
        ink = np.asarray(region.convert("L")) < 160
    gap = int(first.right - x0), int(second.left - x0)
    left = _grid_rules(ink[:, :gap[0]], scale)
    right = _grid_rules(ink[:, gap[1]:], scale)
    if (not left or not right or abs(y0 + left[0] - top) > scale
            or any(abs(a - b) > .25 * scale for a, b in zip(left, right))):
        return entries, []
    end = _caption_end(ink, max(left[-1], right[-1]) + round(.3 * scale), gap, scale)
    # A bilingual page consisting entirely of tables has no verified
    # transition to dictionary columns. Leave every row untouched.
    if end is None or any(sum(e.x == c.left and e.y > y0 + end for e in entries) < 3
                          for c in columns):
        return entries, []
    rejected = []
    kept = []
    for entry in entries:
        if (entry.x in (first.left, second.left)
                and y0 + min(left[0], right[0]) - .3 * scale <= entry.y < y0 + end
                and entry.ocr_source == "page_understanding:ordinary_layout_role"
                and not (entry.word or entry.manually_selected or entry.ocr_oversized_cjk
                         or entry.ocr_single_cjk)):
            rejected.append({"column": int(entry.x == second.left), "y": int(entry.y),
                             "reason": "intro_grid"})
        else:
            kept.append(entry)
    return kept, rejected
