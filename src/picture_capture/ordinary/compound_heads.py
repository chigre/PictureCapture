"""Adaptive ordinary CJK display glyph with two right-hand attribute rows.

All measurements are relative to the physical ordinary-line height, not DPI,
page name, column count, absolute coordinates, or recognized text. This
strategy is exclusive: a large centered heading is not a compound headword.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any

import numpy as np
from PIL import Image


def compound_head_mode_enabled(layout: Any, settings: Any, *, cjk: bool) -> bool:
    """Never change legacy behavior without an explicit compatible Profile."""
    return bool(
        getattr(settings, "ordinary_compound_head_enabled", False)
        and _compatible_layout(layout, settings, cjk=cjk)
    )


def _compatible_layout(layout: Any, settings: Any, *, cjk: bool) -> bool:
    return bool(
        cjk
        and getattr(settings, "layout_writing_mode", "horizontal-tb") == "horizontal-tb"
        and getattr(settings, "layout_text_direction", "ltr") == "ltr"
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


@dataclass
class CompoundPageProbe:
    """Page-local, nonpersistent physical observations and a routing decision."""
    selected: bool = False
    reason: str = "not_evaluated"
    reference: float = 0.0
    top: int = 0
    columns: list[Any] = field(default_factory=list)
    statistics: dict[str, Any] = field(default_factory=dict)
    supplemental_columns: tuple[int, ...] = ()

    def diagnostic(self) -> dict[str, Any]:
        return {"selected": "compound_attributes" if self.selected else "legacy",
                "reason": self.reason,
                "supplemental_columns": list(self.supplemental_columns), **self.statistics}


def _observe_page(image: Image.Image, layout: Any, settings: Any) -> CompoundPageProbe:
    reference = float(layout.ordinary_line_height)
    top = max(0, int(layout.body_top))
    bottom = min(image.height, int(layout.body_bottom))
    probe = CompoundPageProbe(reference=reference, top=top)
    if not 8 <= reference <= image.height or bottom <= top:
        return probe
    # Project only once. The selector and subsequent role fusion consume
    # exactly the same boxes and row identities, not independent detections.
    with image.convert("L") as gray:
        ink = np.asarray(gray)[top:bottom] < 128
    for position, column in enumerate(layout.columns):
        boxes = find_compound_heads(
            ink, int(column.left), int(column.right), reference,
            minimum_height_ratio=settings.ordinary_compound_head_min_height_ratio,
            lane_width_ratio=settings.ordinary_compound_head_lane_width_ratio,
        )
        matches = match_compound_rows(column, boxes, reference)
        probe.columns.append((position, column, boxes, matches))
    return probe


def _competing_headwords_enabled(settings: Any) -> bool:
    # Exclusive automatic routing is not authorized by an ambiguous mixed
    # headword profile. A manual explicit override remains available.
    if any(bool(getattr(settings, name, True)) for name in (
        "profile_cjk_allow_bracketed_headword",
        "profile_allow_ordinary_left_edge",
        "profile_allow_numbered_prefix",
        "profile_allow_marker_prefix",
    )):
        return True
    if str(getattr(settings, "profile_entry_marker_symbols", "") or "").strip():
        return True
    try:
        templates = json.loads(getattr(settings, "profile_symbol_templates_json", "{}") or "{}")
        return not isinstance(templates, dict) or bool(templates.get("samples"))
    except (TypeError, ValueError):
        return True


def select_compound_head_strategy(image: Image.Image, layout: Any, settings: Any,
                                  *, cjk: bool) -> CompoundPageProbe:
    """Select the exclusive compound strategy only on repeated page evidence.

    Never infer a dictionary identity, learn from a page name, or persist an
    automatic choice to its Profile. Empty columns are not negative evidence.
    A page with insufficient/mixed evidence retains the legacy role path.
    """
    if not _compatible_layout(layout, settings, cjk=cjk):
        return CompoundPageProbe(reason="incompatible_layout")
    if compound_head_mode_enabled(layout, settings, cjk=cjk):
        probe = _observe_page(image, layout, settings)
        probe.selected = True
        probe.reason = "manual_override"
    elif not getattr(settings, "ordinary_compound_head_auto_enabled", False):
        return CompoundPageProbe(reason="automatic_selection_disabled")
    elif _competing_headwords_enabled(settings):
        return CompoundPageProbe(reason="mixed_headword_profile")
    else:
        probe = _observe_page(image, layout, settings)

    counts = [{"column": position, "physical_rows": len(column.lines),
               "candidates": len(boxes), "matched": len(matches)}
              for position, column, boxes, matches in probe.columns]
    total_rows = sum(c["physical_rows"] for c in counts)
    candidates = sum(c["candidates"] for c in counts)
    matched = sum(c["matched"] for c in counts)
    heights = [(box[3] - box[1]) / probe.reference
               for _, _, _, matches in probe.columns for _, box in matches]
    coverage = matched / max(1, total_rows)
    alignment = matched / max(1, candidates)
    median_height = float(np.median(heights)) if heights else 0.0
    probe.statistics = {
        "ordinary_reference_height": probe.reference,
        "physical_rows": total_rows, "candidates": candidates, "matched": matched,
        "row_coverage": round(coverage, 4), "alignment_fraction": round(alignment, 4),
        "median_height_ratio": round(median_height, 4), "columns": counts,
    }
    if probe.selected:
        return probe

    # Independent witnesses: repeated two-band compounds, real-row alignment,
    # the expected head/body proportion, size contrast and consistency across
    # populated columns. Sparse pages with fewer than six heads fail closed.
    supported_columns = all(
        c["matched"] >= 2 and c["matched"] / c["physical_rows"] >= 0.15
        for c in counts if c["physical_rows"] >= 8
    )
    checks = {
        "repetition": matched >= 6,
        "alignment": alignment >= 0.90,
        "head_body_proportion": 0.20 <= coverage <= 0.60,
        "size_contrast": median_height >= 1.35,
        "column_consistency": supported_columns,
    }
    probe.statistics["checks"] = checks
    probe.selected = all(checks.values())
    probe.reason = ("repeated_compound_structure" if probe.selected
                    else "insufficient_compound_structure")
    if not probe.selected:
        # On a short or heterogeneous page do not replace the global strategy.
        # A single column may independently exhibit a repeated compound pattern.
        # Use a stronger local gate than the exclusive page selector and keep
        # all existing entries. This does not run for competing headword Profiles.
        supported = []
        for position, column, boxes, matches in probe.columns:
            local_count = len(matches)
            local_coverage = local_count / max(1, len(column.lines))
            local_heights = [(box[3] - box[1]) / probe.reference for _, box in matches]
            if (local_count >= 3 and local_count == len(boxes)
                    and 0.20 <= local_coverage <= 0.50
                    and min(local_heights) >= 1.35
                    and float(np.median(local_heights)) >= 1.55):
                supported.append(position)
        probe.supplemental_columns = tuple(supported)
        if supported:
            probe.reason = "local_compound_support"
    return probe


def apply_compound_head_roles(image: Image.Image, layout: Any, settings: Any, *,
                              diagnostics=None, probe: CompoundPageProbe | None = None,
                              supplemental: bool = False) -> int:
    """Materialize independently proven heads onto the shared Layout rows.

    A caller-selected probe is consumed once, preserving physical row identity.
    The legacy explicit call still works without a prepared probe.
    """
    from ..models import Entry
    from ..proofreading.classification import register_layout_line_classification

    probe = _observe_page(image, layout, settings) if probe is None else probe
    reference, top = probe.reference, probe.top
    promoted = 0
    for position, column, boxes, matches in probe.columns:
        if supplemental and position not in probe.supplemental_columns:
            continue
        accepted = set()
        blocked = set()
        for line, box in matches:
            if supplemental and any(
                other.role == "entry"
                and box[1] - reference * 0.45 <= float(other.y0) < box[3] + reference * 0.15
                for other in column.lines
            ):
                # Never add a second start inside an existing head and never
                # replace an existing entry's classification in fallback mode.
                blocked.add(box)
                continue
            accepted.add(box)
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
            for box in boxes:
                x0, y0, x1, y1 = box
                canonical = (x0, top + y0, x1, top + y1)
                diagnostics.append({
                    "column": position, "canonical_box": canonical,
                    "source_box": canonical, "reference_height": reference,
                    "height_ratio": round((y1 - y0) / reference, 3),
                    "status": ("accepted" if box in accepted else
                               "existing_entry_conflict" if box in blocked else "rejected_row_front"),
                    "detector_output": box in accepted,
                    "evidence": "compound_attributes",
                    **({"supplemental": True} if supplemental else {}),
                })
    return promoted
