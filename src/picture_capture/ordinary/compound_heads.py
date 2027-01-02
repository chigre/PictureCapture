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
    recovered: dict[tuple[int, int, int, int], int] | None = None,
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
    runs = _ink_runs(active, max(1, round(reference * 0.22)))

    def candidate(start: int, end: int):
        if not reference * minimum_height_ratio <= end - start <= reference * 2.70:
            return None
        y0 = max(0, start - round(reference * 0.35))
        y1 = min(ink.shape[0], end + round(reference * 0.15))
        context = ink[y0:y1, context_left:context_right]
        active_context = np.count_nonzero(context, axis=1) >= max(3, round(reference * 0.042))
        bands = [(a, b) for a, b in _ink_runs(active_context, max(1, round(reference * 0.05)))
                 if b - a >= reference * 0.12]
        if len(bands) != 2:
            return None
        _, xs = np.nonzero(strip[start:end])
        if xs.size:
            return (x0 + int(xs.min()), start, x0 + int(xs.max()) + 1, end)
        return None

    boxes = []
    index = 0
    while index < len(runs):
        start, end = runs[index]
        if index + 1 < len(runs):
            lower_start, lower_end = runs[index + 1]
            gap = lower_start - end
            # The ordinary bridge remains 0.22h. Only a thin, sufficiently
            # wide upper stroke and its substantial aligned lower glyph may
            # cross the additional gap, and the complete envelope must pass
            # the same height and dual-attribute checks as ordinary heads.
            if (0 < gap <= round(reference * 0.28)
                    and end - start <= reference * 0.25
                    and lower_end - lower_start >= reference * 0.85
                    and lower_end - start <= reference * 2.70):
                upper = np.flatnonzero(strip[start:end].any(axis=0))
                lower = np.flatnonzero(strip[lower_start:lower_end].any(axis=0))
                if upper.size and lower.size:
                    upper_width = int(upper[-1] - upper[0] + 1)
                    lower_width = int(lower[-1] - lower[0] + 1)
                    overlap = max(0, int(min(upper[-1], lower[-1]) - max(upper[0], lower[0]) + 1))
                    if (upper_width >= reference * 0.65 and lower_width >= reference * 0.65
                            and overlap >= 0.65 * min(upper_width, lower_width)):
                        merged = candidate(start, lower_end)
                        if merged is not None:
                            boxes.append(merged)
                            if recovered is not None:
                                recovered[merged] = gap
                            index += 2
                            continue
        box = candidate(start, end)
        if box is not None:
            boxes.append(box)
        index += 1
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


def _recover_attribute_aligned_shapes(
    ink, left, right, reference, *, minimum_height_ratio, lane_width_ratio, strict,
):
    """Bounded additional glyph hypotheses; never replace strict candidates.

    A broad glyph can have three or four separated horizontal strokes, or
    occupy slightly less height than its two independent attribute rows.
    Require the FULL consecutive attribute bands, aligned stroke widths,
    and a small within-glyph gap. No dictionary text or absolute page
    coordinates participate. The caller authorizes this only after strict
    repeated compound evidence has established the local strategy.
    """
    r = reference
    minimum, lane = minimum_height_ratio, lane_width_ratio
    x0 = max(0, left - round(r * .45))
    x1 = min(right, left + round(r * lane))
    cl = left + round(r * max(2.30, lane + .30))
    cr = min(right, left + round(r * 8))
    if x1 <= x0 or cr - cl < r * 2:
        return []
    strip = ink[:, x0:x1]
    bands = [(a, b) for a, b in _ink_runs(
        np.count_nonzero(ink[:, cl:cr], axis=1) >= max(3, round(r * .042)),
        max(1, round(r * .05)),
    ) if b - a >= r * .12]
    runs = _ink_runs(np.count_nonzero(strip, axis=1) >= max(2, round(r * .028)),
                     max(1, round(r * .22)))

    def attributes_align(a, b):
        for (u, v), (w, t) in zip(bands, bands[1:]):
            if u > a + .15 * r:
                break
            if abs(u - a) > .15 * r:
                continue
            if not (.65 * r <= w - u <= 1.20 * r
                    and .28 * r <= v - u <= .85 * r
                    and .35 * r <= t - w <= 1.05 * r):
                continue
            if (minimum * r <= t - u <= 2.20 * r
                    and abs(t - b) <= .35 * r and w < b and v <= w):
                return True
        return False

    def horizontal_bounds(a, b):
        xs = np.flatnonzero(strip[a:b].any(axis=0))
        return (x0 + int(xs[0]), x0 + int(xs[-1]) + 1) if xs.size else (0, 0)

    result = []
    for index, (a, _) in enumerate(runs):
        for count in (4, 3, 1):
            group = runs[index:index + count]
            if len(group) != count:
                continue
            b = group[-1][1]
            if any(a < box[3] and b > box[1]
                   for box in (*strict, *(item[0] for item in result))):
                continue
            # The strict height control remains unchanged. The narrow
            # contextual exception still requires a full attribute span at
            # least the configured height, and a genuinely broad glyph.
            if not max(1.35, minimum - .15) * r <= b - a <= 2.70 * r:
                continue
            left_x, right_x = horizontal_bounds(a, b)
            if right_x - left_x < 1.40 * r or not attributes_align(a, b):
                continue
            if count == 1:
                if b - a >= minimum * r:
                    continue
                reason, gap = "broad_glyph_aligned_attribute_extent", 0
            else:
                gaps = [group[j + 1][0] - group[j][1] for j in range(count - 1)]
                if any(not 0 < gap <= round(.36 * r) for gap in gaps):
                    continue
                if any(v - u > .60 * r for u, v in group):
                    continue
                bounds = [horizontal_bounds(u, v) for u, v in group]
                if any(y - x < .95 * r for x, y in bounds):
                    continue
                if any(min(y, t) - max(x, w) < .70 * min(y - x, t - w)
                       for (x, y), (w, t) in zip(bounds, bounds[1:])):
                    continue
                reason, gap = "aligned_multiple_horizontal_strokes", max(gaps)
            result.append(((left_x, a, right_x, b), reason, gap))
            break
    return result


def _coherent_attribute_pair(ink, left, right, box, reference, lane_width_ratio):
    """Reject clipped/overlapping prose rows masquerading as attribute pairs.

    A compound has two distinct adjacent bands in the right-hand context.
    The upper band begins near the glyph top and has nontrivial height;
    the separation is approximately one ordinary line. Only measurements
    on ink pixels are used, not text or the saved PDIC.
    """
    r = float(reference)
    _, start, _, end = box
    cl = max(0, left + round(r * max(2.30, lane_width_ratio + .30)))
    cr = min(ink.shape[1], right, left + round(r * 8.0))
    y0 = max(0, start - round(r * .35))
    y1 = min(ink.shape[0], end + round(r * .15))
    if cr <= cl or y1 <= y0:
        return False
    context = ink[y0:y1, cl:cr]
    bands = [(y0+a, y0+b) for a,b in _ink_runs(
        np.count_nonzero(context, axis=1) >= max(3, round(r * .042)),
        max(1, round(r * .05)),
    ) if b-a >= r * .12]
    if len(bands) != 2:
        return False
    (u,v),(w,t) = bands
    return bool(.65*r <= w-u <= 1.20*r
                and .28*r <= v-u <= 1.00*r
                and .20*r <= t-w <= 1.05*r
                and v <= w)


def _filter_sparse_page_pairs(probe, ink, settings):
    """Apply the stricter witness only to the new sparse-page rescue."""
    if not probe.statistics.get("sparse_page_additive_recovery"):
        return probe
    updated = []
    rejected = 0
    for position,column,boxes,matches in probe.columns:
        kept = [(row,box) for row,box in matches if _coherent_attribute_pair(
            ink, int(column.left), int(column.right), box, probe.reference,
            settings.ordinary_compound_head_lane_width_ratio,
        )]
        rejected += len(matches)-len(kept)
        kept_boxes = {box for _,box in kept}
        updated.append((position,column,[box for box in boxes if box in kept_boxes],kept))
    probe.columns = updated
    probe.statistics["sparse_attribute_pair_rejected"] = rejected
    return probe


def _recover_observed_shapes(probe, ink, settings):
    """Add only row-anchored hypotheses in independently authorized columns."""
    if not probe.selected and not probe.supplemental_columns:
        return probe
    updated = []
    candidates = matched = 0
    for position, column, boxes, matches in probe.columns:
        if (len(matches) < 3
                or (not probe.selected and position not in probe.supplemental_columns)):
            updated.append((position, column, boxes, matches))
            continue
        new = _recover_attribute_aligned_shapes(
            ink, int(column.left), int(column.right), probe.reference,
            minimum_height_ratio=settings.ordinary_compound_head_min_height_ratio,
            lane_width_ratio=settings.ordinary_compound_head_lane_width_ratio,
            strict=boxes,
        )
        candidates += len(new)
        used = {id(row) for row, _ in matches}
        added = []
        for box, reason, gap in new:
            # Do not synthesize a row or reuse a strict candidate's row.
            if not column.lines:
                continue
            row = min(column.lines, key=lambda item: abs(float(item.y0) - box[1]))
            if (id(row) in used or abs(float(row.y0) - box[1]) > .20 * probe.reference):
                continue
            if (reason == "broad_glyph_aligned_attribute_extent"
                    and float(row.y1) < box[3] - .20 * probe.reference):
                continue
            used.add(id(row))
            added.append((row, box))
            probe.shape_recoveries[(position, box)] = reason
            if gap:
                probe.recovered_strokes[(position, box)] = gap
            matched += 1
        updated.append((position, column,
                        sorted([*boxes, *(box for _, box in added)], key=lambda box: box[1]),
                        sorted([*matches, *added], key=lambda item: item[1][1])))
    probe.columns = updated
    if candidates:
        probe.statistics["shape_recovery_candidates"] = candidates
        probe.statistics["shape_recovery_matched"] = matched
    return probe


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
    recovered_strokes: dict[tuple[int, tuple[int, int, int, int]], int] = field(default_factory=dict)
    shape_recoveries: dict[tuple[int, tuple[int, int, int, int]], str] = field(default_factory=dict)
    protected_stroke_anchors: list[tuple[int, int, int]] = field(default_factory=list)
    # Accepted visual envelopes, independently of any later separator movement.
    accepted_envelopes: list[tuple[int, int, int, int]] = field(default_factory=list)

    def diagnostic(self) -> dict[str, Any]:
        return {"selected": "compound_attributes" if self.selected else "legacy",
                "reason": self.reason,
                "supplemental_columns": list(self.supplemental_columns), **self.statistics}


def _observe_page(image: Image.Image, layout: Any, settings: Any, *,
                  reference: float | None = None, ink: np.ndarray | None = None) -> CompoundPageProbe:
    reference = float(layout.ordinary_line_height if reference is None else reference)
    top = max(0, int(layout.body_top))
    bottom = min(image.height, int(layout.body_bottom))
    probe = CompoundPageProbe(reference=reference, top=top)
    if not 8 <= reference <= image.height or bottom <= top:
        return probe
    # Project only once. The selector and subsequent role fusion consume
    # exactly the same boxes and row identities, not independent detections.
    if ink is None:
        with image.convert("L") as gray:
            ink = np.asarray(gray)[top:bottom] < 128
    for position, column in enumerate(layout.columns):
        recovered: dict[tuple[int, int, int, int], int] = {}
        boxes = find_compound_heads(
            ink, int(column.left), int(column.right), reference,
            recovered=recovered,
            minimum_height_ratio=settings.ordinary_compound_head_min_height_ratio,
            lane_width_ratio=settings.ordinary_compound_head_lane_width_ratio,
        )
        matches = match_compound_rows(column, boxes, reference)
        probe.recovered_strokes.update({(position, box): gap for box, gap in recovered.items()})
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


def _independent_reference(layout: Any) -> float | None:
    """A repeated, tight physical-row height cluster can challenge the prior.

    Do not use a joint median of large and small glyphs; a retry requires
    at least eight rows, a majority cluster, and a material scale difference.
    A minority near the existing prior vetoes a competing large-glyph cluster.
    """
    prior = float(layout.ordinary_line_height)
    if not np.isfinite(prior) or prior < 8:
        return None
    heights = np.asarray([
        float(row.y1) - float(row.y0)
        for column in layout.columns for row in column.lines
        if float(row.y1) > float(row.y0)
    ], dtype=float)
    heights = heights[np.isfinite(heights)]
    if heights.size < 8:
        return None
    near_prior = np.count_nonzero((heights >= prior * .85) & (heights <= prior * 1.15))
    if near_prior >= max(4, round(.25 * heights.size)):
        return None
    center = float(np.median(heights))
    if not .65 <= center / prior <= 1.80 or .85 < center / prior < 1.15:
        return None
    consistent = heights[(heights >= center * .85) & (heights <= center * 1.15)]
    if consistent.size < max(8, round(.65 * heights.size)):
        return None
    return float(np.median(consistent))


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
        with image.convert("L") as gray:
            ink = np.asarray(gray)[max(0, int(layout.body_top)):min(image.height, int(layout.body_bottom))] < 128
        probe = _observe_page(image, layout, settings, ink=ink)
        probe.selected = True
        probe.reason = "manual_override"
        return _recover_observed_shapes(_evaluate_probe(probe), ink, settings)
    if not getattr(settings, "ordinary_compound_head_auto_enabled", False):
        return CompoundPageProbe(reason="automatic_selection_disabled")
    if _competing_headwords_enabled(settings):
        return CompoundPageProbe(reason="mixed_headword_profile")

    # A successful primary observation never incurs a retry. If the physical
    # scale is independently contradicted, reuse the same binary image for
    # one bounded alternate-scale projection. Manual settings are not changed.
    top = max(0, int(layout.body_top))
    bottom = min(image.height, int(layout.body_bottom))
    if bottom <= top:
        return CompoundPageProbe(reason="invalid_body_bounds")
    with image.convert("L") as gray:
        ink = np.asarray(gray)[top:bottom] < 128
    primary = _evaluate_probe(_observe_page(image, layout, settings, ink=ink))
    if primary.selected or primary.supplemental_columns:
        return _filter_sparse_page_pairs(
            _recover_observed_shapes(primary, ink, settings), ink, settings,
        )
    alternate_reference = _independent_reference(layout)
    if alternate_reference is None:
        return primary
    alternate = _evaluate_probe(_observe_page(
        image, layout, settings, reference=alternate_reference, ink=ink,
    ))
    # A different scale is not a licence to relax routing gates. Only an
    # independently validated page with more matched heads can replace primary.
    selected = alternate.selected and (
        alternate.statistics["matched"] > primary.statistics["matched"]
    )
    retry = {"prior_reference": primary.reference, "tested_reference": alternate.reference,
             "prior_matched": primary.statistics["matched"],
             "tested_matched": alternate.statistics["matched"],
             "accepted": bool(selected), "checks": alternate.statistics.get("checks", {})}
    chosen = alternate if selected else primary
    chosen.statistics["scale_retry"] = retry
    if selected:
        chosen.reason = "repeated_compound_structure_scale_recovery"
    return _recover_observed_shapes(chosen, ink, settings)


def _evaluate_probe(probe: CompoundPageProbe) -> CompoundPageProbe:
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
        "recovered_stroke_candidates": len(probe.recovered_strokes),
        "recovered_stroke_matched": sum(
            (position, box) in probe.recovered_strokes
            for position, _, _, matches in probe.columns for _, box in matches
        ),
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
        # Long definitions dilute row coverage without contradicting the
        # geometry of their genuine heads. Two independently supported peer
        # columns plus five strictly aligned local compounds authorize only
        # additive recovery in that sparse column, not exclusive routing.
        sparse = []
        if len(supported) >= 2:
            for position, column, boxes, matches in probe.columns:
                if position in supported:
                    continue
                count = len(matches)
                local_coverage = count / max(1, len(column.lines))
                heights = [(box[3] - box[1]) / probe.reference for _, box in matches]
                if (count >= 5 and count == len(boxes) and local_coverage < .20
                        and min(heights) >= 1.35 and float(np.median(heights)) >= 1.55):
                    sparse.append(position)
            if sparse:
                probe.statistics["sparse_compound_columns"] = sparse
        probe.supplemental_columns = tuple(sorted([*supported, *sparse]))
        if probe.supplemental_columns:
            probe.reason = "local_compound_support"

        # Long definitions dilute headword/row coverage even when both
        # attribute bands and the row alignment are consistently proven.
        # Do not switch to exclusive routing. A second independent lane
        # witness plus repeated compounds in every populated lane permits
        # additive recovery only, with existing entries protected.
        populated = [c for c in counts if c["physical_rows"] >= 8]
        if (not probe.supplemental_columns
                and len(populated) >= 2 and matched >= 16
                and alignment == 1.0 and .12 <= coverage <= .60
                and median_height >= 1.55
                and all(c["matched"] >= 3 and c["matched"] == c["candidates"]
                        for c in populated)
                and sum(c["matched"] >= 8 for c in populated) >= 2
                and all(c["matched"] == c["candidates"] for c in counts)):
            probe.supplemental_columns = tuple(sorted(
                set(probe.supplemental_columns) | {c["column"] for c in populated}
            ))
            probe.reason = "repeated_sparse_compound_support"
            probe.statistics["sparse_page_additive_recovery"] = True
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
            probe.accepted_envelopes.append((position + 1, top + int(line.y0),
                                             top + box[1], top + box[3]))
            if (position, box) in probe.recovered_strokes or (position, box) in probe.shape_recoveries:
                # Stable physical-row coordinates, not Python object identity,
                # survive the normal diagnostic/cache and worker boundaries.
                # Protect only accepted recovered strokes, never a conflict.
                probe.protected_stroke_anchors.append((
                    position + 1, top + int(line.y0), max(top, top + box[1] - 1),
                ))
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
                    **({"stroke_merge_gap_px": probe.recovered_strokes[(position, box)],
                        "stroke_merge_reason": probe.shape_recoveries.get(
                            (position, box), "aligned_upper_stroke_dual_attributes")}
                       if (position, box) in probe.recovered_strokes else {}),
                    **({"shape_recovery_reason": probe.shape_recoveries[(position, box)]}
                       if (position, box) in probe.shape_recoveries else {}),
                    **({"supplemental": True} if supplemental else {}),
                })
    return promoted


def protected_compound_row_y(understanding: Any, column_index: int, coarse_y: int) -> int | None:
    """Upper bound on separator Y for an accepted detached-stroke recovery."""
    strategy = getattr(understanding, "ordinary_strategy", {}) or {}
    for column, anchor, upper_bound in strategy.get("protected_stroke_anchors", ()):
        if column == column_index and anchor == coarse_y:
            return int(upper_bound)
    return None


def audit_compound_output(understanding: Any, entries: list[Any]) -> dict[str, Any]:
    """Read-only comparison of proven compound envelopes and actual final lines.

    Use stable column coordinates and one-to-one spatial association. This is
    an audit, not an authority to bypass a page template or SECTION exclusion,
    move an existing marker, or create a new one. It also catches a line that
    survived but lies inside a glyph, which count-only scoring cannot detect.
    """
    strategy = getattr(understanding, "ordinary_strategy", {}) or {}
    envelopes = strategy.get("accepted_envelopes", ())
    if not envelopes:
        return {}
    layout = understanding.layout
    if getattr(getattr(layout, "transform", None), "kind", None) != "identity":
        return {}
    ref = max(8.0, float(strategy.get("ordinary_reference_height",
                                      layout.ordinary_line_height)))
    columns = list(layout.columns)
    candidates = []
    for entry_index, entry in enumerate(entries):
        if not columns:
            break
        index = min(range(len(columns)), key=lambda c: abs(int(columns[c].left) - int(entry.x)))
        if abs(int(columns[index].left) - int(entry.x)) <= max(8, ref * .80):
            candidates.append((entry_index, index + 1, int(entry.y)))
    possible = sorted(
        (abs(y - anchor), head_index, entry_index, y)
        for head_index, (column, anchor, top, bottom) in enumerate(envelopes)
        for entry_index, entry_column, y in candidates
        if column == entry_column and top - ref * 1.25 <= y < bottom
    )
    matched, used = {}, set()
    for _, head_index, entry_index, y in possible:
        if head_index not in matched and entry_index not in used:
            matched[head_index] = y
            used.add(entry_index)
    issues = []
    for index, (column, anchor, top, bottom) in enumerate(envelopes):
        y = matched.get(index)
        if y is None or y > top:
            issues.append({"column": column, "physical_row_y": anchor,
                           "glyph_top": top, "glyph_bottom": bottom, "final_y": y,
                           "status": "missing_or_filtered" if y is None else "separator_inside_glyph"})
    return {"proven_heads": len(envelopes), "matched_final_lines": len(matched),
            "missing_or_filtered": sum(item["status"] == "missing_or_filtered" for item in issues),
            "separator_inside_glyph": sum(item["status"] == "separator_inside_glyph" for item in issues),
            "issues": issues, "association": "one_to_one_spatial_not_causal"}
