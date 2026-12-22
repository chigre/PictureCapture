"""Offline existing-marker trajectory diagnostic with fixed canonical geometry.

This calls the production ink-top leaf, never the project save workflow.
Input marker identity and independently reviewed acceptable Y intervals are
supplied by the caller; no OCR, matching, coordinate transform or tuning.
"""
from __future__ import annotations

from collections import defaultdict
from itertools import combinations

import numpy as np

from picture_capture.refinement.top_edge import refine_existing_marker_to_ink_top


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _validated_rows(gray, markers):
    _require(isinstance(gray, np.ndarray) and gray.ndim == 2
             and gray.dtype == np.uint8 and min(gray.shape) > 0,
             "canonical grayscale uint8 image required")
    height, width = gray.shape
    _require(isinstance(markers, list) and bool(markers), "markers required")
    ids, coords = set(), set()
    for row in markers:
        _require(isinstance(row, dict), "invalid marker")
        for key in ("id", "lane"):
            value = row.get(key)
            _require(isinstance(value, str) and bool(value.strip())
                     and value == value.strip(), "invalid " + key)
        _require(isinstance(row.get("word"), str), "invalid word")
        _require(row["id"] not in ids, "duplicate marker id")
        ids.add(row["id"])
        for key in ("x", "y", "line_height", "column_left", "column_right",
                    "lower_bound", "upper_bound"):
            _require(type(row.get(key)) is int, "integer required: " + key)
        x, y = row["x"], row["y"]
        _require(0 <= row["column_left"] <= x < row["column_right"] <= width
                 and 0 <= row["lower_bound"] <= y < row["upper_bound"] <= height
                 and row["line_height"] >= 2, "invalid fixed geometry")
        _require((x, y) not in coords, "duplicate initial coordinates")
        coords.add((x, y))
        interval = row.get("acceptable_y")
        _require(isinstance(interval, list) and len(interval) == 2
                 and all(type(v) is int for v in interval)
                 and row["lower_bound"] <= interval[0] <= interval[1] < row["upper_bound"],
                 "invalid independently reviewed interval")
    return markers


def _error(y, interval):
    return max(interval[0]-y, 0, y-interval[1])


def _page_risks(rows, positions):
    coords = defaultdict(list)
    lanes = defaultdict(list)
    for row, y in zip(rows, positions):
        coords[(row["x"], y)].append(row["id"])
        lanes[row["lane"]].append((row, y))
    collisions = [ids for ids in coords.values() if len(ids) > 1]
    inversions = []
    for members in lanes.values():
        for (a, ya), (b, yb) in combinations(members, 2):
            if (a["y"]-b["y"]) * (ya-yb) < 0:
                inversions.append([a["id"], b["id"]])
    return collisions, inversions


def evaluate_trajectory(gray, markers, settings, *, max_steps=5):
    """Retain original order and report hypothetical repeated leaf proposals.

    Stop on fixed point, cycle, collision or step cap. Same-lane inversions
    are diagnostic only, not a claim about the production persistence guard.
    No coordinates, words, settings or image bytes are changed in place.
    """
    _require(type(max_steps) is int and 1 <= max_steps <= 20,
             "max_steps must be integer 1..20")
    rows = _validated_rows(gray, markers)
    initial = tuple(row["y"] for row in rows)
    current = initial
    seen = {initial}
    steps = []
    cumulative = [0] * len(rows)
    termination = "step_limit"
    for index in range(1, max_steps+1):
        after, diagnostics = [], []
        for row, y in zip(rows, current):
            chosen, detail = refine_existing_marker_to_ink_top(
                gray, y, row["line_height"], settings, anchor_x=row["x"],
                column_left=row["column_left"], column_right=row["column_right"],
                lower_bound=row["lower_bound"], upper_bound=row["upper_bound"])
            _require(type(chosen) is int and row["lower_bound"] <= chosen < row["upper_bound"],
                     "refinement returned invalid Y")
            limit = max(0, round(row["line_height"] * max(
                0., min(1.5, float(settings.separator_y_max_shift_ratio)))))
            _require(abs(chosen-y) <= limit, "refinement exceeded single-step bound")
            after.append(chosen)
            diagnostics.append(detail)
        after = tuple(after)
        collisions, inversions = _page_risks(rows, after)
        steps.append({"iteration": index, "y": list(after), "diagnostics": diagnostics,
                      "collision_ids": collisions, "inversion_ids": inversions})
        if collisions:
            # The proposed page has not been accepted into the trajectory.
            termination = "collision"
            break
        for i, (old, new) in enumerate(zip(current, after)):
            cumulative[i] += abs(new-old)
        if after == current:
            termination = "fixed_point"
            break
        current = after
        if current in seen:
            termination = "cycle"
            break
        seen.add(current)
    results = []
    for i, (row, end) in enumerate(zip(rows, current)):
        start = row["y"]
        results.append({"id": row["id"], "lane": row["lane"], "word": row["word"],
                        "x": row["x"], "initial_y": start, "final_y": end,
                        "acceptable_y": list(row["acceptable_y"]),
                        "initial_error_px": _error(start, row["acceptable_y"]),
                        "final_error_px": _error(end, row["acceptable_y"]),
                        "cumulative_shift_px": cumulative[i], "net_shift_px": end-start})
    return {"format": "picture-capture-existing-marker-trajectory-v1",
            "termination": termination, "steps": steps, "markers": results,
            "initial_in_range": sum(r["initial_error_px"] == 0 for r in results),
            "final_in_range": sum(r["final_error_px"] == 0 for r in results)}
