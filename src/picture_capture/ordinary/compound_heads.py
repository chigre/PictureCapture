"""Opt-in ordinary CJK display glyph with two right-hand attribute rows.

All measurements are relative to the physical ordinary-line height, not DPI,
page name, column count, absolute coordinates, or recognized text. This
strategy is exclusive: a large centered heading is not a compound headword.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image


def compound_head_mode_enabled(layout: Any, settings: Any, *, cjk: bool) -> bool:
    """Never change legacy behavior without an explicit compatible Profile."""
    return bool(
        getattr(settings, "ordinary_compound_head_enabled", False)
        and cjk
        and getattr(settings, "profile_cjk_allow_single_headword", True)
        and getattr(layout, "indent_type", None) == "none"
        and getattr(getattr(layout, "transform", None), "kind", None) == "identity"
    )


def _ink_runs(active: np.ndarray, gap: int) -> list[tuple[int, int]]:
    indexes = np.flatnonzero(active)
    if not indexes.size:
        return []
    return [(int(run[0]), int(run[-1]) + 1) for run in
            np.split(indexes, np.flatnonzero(np.diff(indexes) > gap + 1) + 1)]


def find_compound_heads(
    ink: np.ndarray, left: int, right: int, reference: float,
    *, minimum_height_ratio: float = 1.10, lane_width_ratio: float = 1.80,
) -> list[tuple[int, int, int, int]]:
    """Return half-open ink boxes in a body-local, page-X coordinate system."""
    if ink.ndim != 2 or not 8 <= reference <= ink.shape[0]:
        return []
    right = min(int(right), ink.shape[1])
    if not 0 <= left < right:
        return []
    x0 = max(0, left - round(reference * 0.45))
    x1 = min(right, left + round(reference * lane_width_ratio))
    context_left = left + round(reference * max(2.30, lane_width_ratio + 0.30))
    context_right = min(right, left + round(reference * 8.0))
    if x1 <= x0 or context_right - context_left < reference * 2.0:
        return []
    strip = ink[:, x0:x1]
    # The vertical gap joins sparse strokes but not ordinary line spacing.
    active = np.count_nonzero(strip, axis=1) >= max(2, round(reference * 0.028))
    boxes = []
    for start, end in _ink_runs(active, max(1, round(reference * 0.22))):
        if not reference * minimum_height_ratio <= end - start <= reference * 2.70:
            continue
        y0 = max(0, start - round(reference * 0.35))
        y1 = min(ink.shape[0], end + round(reference * 0.15))
        context = ink[y0:y1, context_left:context_right]
        active_context = np.count_nonzero(context, axis=1) >= max(3, round(reference * 0.042))
        bands = [(a, b) for a, b in _ink_runs(active_context, max(1, round(reference * 0.05)))
                 if b - a >= reference * 0.12]
        if len(bands) != 2:
            continue
        # A single multi-line glyph or incidental body mark without two
        # separate right-side text bands must not authorize a role change.
        _, xs = np.nonzero(strip[start:end])
        if xs.size:
            boxes.append((x0 + int(xs.min()), start, x0 + int(xs.max()) + 1, end))
    return boxes


def match_compound_rows(column: Any, boxes: list[tuple[int, int, int, int]], reference: float):
    """Match only to existing physical rows, once per row, without synthesizing Y."""
    lines = list(getattr(column, "lines", ()) or ())
    matches = []
    used = set()
    for box in boxes:
        if not lines:
            break
        line = min(lines, key=lambda row: abs(float(row.y0) - box[1]))
        if abs(float(line.y0) - box[1]) > reference * 0.45 or id(line) in used:
            continue
        used.add(id(line))
        matches.append((line, box))
    return matches


def apply_compound_head_roles(image: Image.Image, layout: Any, settings: Any, *, diagnostics=None) -> int:
    """Materialize independently proven heads onto the shared Layout rows.

    Called only for explicitly selected horizontal CJK compound-head projects.
    The caller has neutralized indentation roles; no legacy large-head pass
    may subsequently promote a centered category heading back into an entry.
    """
    from ..models import Entry
    from ..proofreading.classification import register_layout_line_classification

    reference = float(layout.ordinary_line_height)
    if not 8 <= reference <= image.height:
        return 0
    top = max(0, int(layout.body_top))
    bottom = min(image.height, int(layout.body_bottom))
    if bottom <= top:
        return 0
    with image.convert("L") as gray:
        ink = np.asarray(gray)[top:bottom] < 128
    promoted = 0
    for position, column in enumerate(layout.columns):
        boxes = find_compound_heads(
            ink, int(column.left), int(column.right), reference,
            minimum_height_ratio=settings.ordinary_compound_head_min_height_ratio,
            lane_width_ratio=settings.ordinary_compound_head_lane_width_ratio,
        )
        matches = match_compound_rows(column, boxes, reference)
        for line, box in matches:
            height = float(box[3] - box[1])
            if line.role != "entry":
                promoted += 1
            line.role = "entry"
            evidence = Entry(
                word="", x=int(column.left), y=top + int(line.y0),
                ocr_source="ordinary_large_head_evidence:compound_attributes",
                issue_type="ORDINARY_OVERSIZED_DISPLAY_HEAD_COMPOUND_ATTRIBUTES",
                ocr_visual_run_height=height, ocr_line_height_reference=reference,
                ocr_leading_height_ratio=height / reference,
                ocr_single_cjk=True, ocr_oversized_cjk=True,
            )
            register_layout_line_classification(line, evidence)
        if diagnostics is not None:
            matched = {box for _, box in matches}
            for box in boxes:
                x0, y0, x1, y1 = box
                canonical = (x0, top + y0, x1, top + y1)
                diagnostics.append({
                    "column": position, "canonical_box": canonical,
                    "source_box": canonical, "reference_height": reference,
                    "height_ratio": round((y1 - y0) / reference, 3),
                    "status": "accepted" if box in matched else "rejected_row_front",
                    "detector_output": box in matched,
                    "evidence": "compound_attributes",
                })
    return promoted
