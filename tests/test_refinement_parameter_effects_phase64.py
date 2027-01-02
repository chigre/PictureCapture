"""Manual control equivalence and Settings Center grouping regressions."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from picture_capture.refinement.parameter_effects import manual_effective_controls
from picture_capture.refinement.top_edge import refine_existing_marker_to_ink_top
from picture_capture.ui.settings.refinement_settings_help import (
    partition_refinement_fields, refinement_status_text,
)
from picture_capture.ui.settings import schema
from study_parameter_schema import describe_study_parameters
import run_existing_marker_study as study
import run_existing_marker_batch as batch
from test_existing_marker_study_phase55 import fixture, save
from test_existing_marker_batch_phase56 import make_batch

BASE = dict(separator_y_max_shift_ratio=.45, paddle_separator_search_ratio=.30,
            paddle_separator_safety_px=2, paddle_separator_roi_width_ratio=100.,
            paddle_separator_column_margin=8, paddle_separator_band_radius=2)
ROW = dict(line_height=26, column_left=10, column_right=110, x=15)


def settings(changes):
    return SimpleNamespace(**{**BASE, **changes})


@pytest.mark.parametrize("a,b", [
    ({"paddle_separator_safety_px": 0}, {"paddle_separator_safety_px": 1}),
    ({"paddle_separator_band_radius": 1}, {"paddle_separator_band_radius": 100}),
    ({"paddle_separator_column_margin": 10}, {"paddle_separator_column_margin": 2000}),
    ({"paddle_separator_roi_width_ratio": 65}, {"paddle_separator_roi_width_ratio": 100}),
    ({"paddle_separator_search_ratio": .05}, {"paddle_separator_search_ratio": .30}),
    ({"separator_y_max_shift_ratio": 0}, {"separator_y_max_shift_ratio": .01}),
])
def test_equivalent_derived_controls_match_actual_leaf(a, b):
    left, right = settings(a), settings(b)
    assert manual_effective_controls(ROW, left) == manual_effective_controls(ROW, right)
    rng = np.random.default_rng(6427)
    for i in range(16):
        gray = np.full((170, 130), 255, np.uint8)
        gray[40:61, 15:85] = 0
        gray[90:111, 15:85] = 0
        if i:
            for _ in range(5):
                y, x = rng.integers([0, 10], [155, 100])
                gray[y:y+8, x:x+6] = int(rng.integers(0, 200))
        for coarse in (32, 37, 82, 88):
            args = dict(anchor_x=15, column_left=10, column_right=110,
                        lower_bound=0, upper_bound=170)
            assert refine_existing_marker_to_ink_top(gray, coarse, 26, left, **args) == (
                refine_existing_marker_to_ink_top(gray, coarse, 26, right, **args))


def test_different_controls_are_not_claimed_equal():
    assert manual_effective_controls(ROW, settings({})) == {
        "max_shift_px": 12, "min_gap_px": 2, "edge_exclusion_px": 8,
        "anchor_width_px": 65, "scan_radius_px": 12, "bridge_one_row": True}
    assert manual_effective_controls(ROW, settings({"paddle_separator_search_ratio": .8}))["scan_radius_px"] == 21
    assert manual_effective_controls(ROW, settings({"paddle_separator_band_radius": 0}))["bridge_one_row"] is False


def test_ui_partition_preserves_all_fields():
    daily, shared, automatic = partition_refinement_fields(schema.SEPARATOR_Y_FIELDS)
    assert [len(daily), len(shared), len(automatic)] == [4, 2, 4]
    assert len(set(daily + shared + automatic)) == len(schema.SEPARATOR_Y_FIELDS)
    assert set(daily + shared + automatic) == set(schema.SEPARATOR_Y_FIELDS)
    assert all(key.startswith("separator_y_ink_safe_") for key in automatic)
    assert "extra" in partition_refinement_fields((*schema.SEPARATOR_Y_FIELDS, "extra"))[1]


def test_status_notes_and_incomplete_edits():
    status = refinement_status_text(False, "0", "0", "2")
    assert all(word in status for word in ("已关闭", "不会移动", "0与1等效", "所有正整数等效"))
    assert "桥接：关闭" in refinement_status_text(True, ".45", "2", "0")
    status = refinement_status_text(True, "", "-", "nan")
    assert "已开启" in status and "桥接" not in status


def test_single_page_records_control_equivalence(tmp_path):
    path = fixture(tmp_path)
    doc = json.loads(path.read_bytes())
    doc["configurations"].append({"name": "band3", "overrides": {"paddle_separator_band_radius": 3}})
    save(path, doc)
    report = study.run(path)
    configs = {c["name"]: c["trajectory"]["markers"][0] for c in report["configurations"]}
    assert configs["baseline"]["same_fixed_geometry_controls_as_baseline"] is True
    assert configs["gap4"]["same_fixed_geometry_controls_as_baseline"] is False
    assert configs["band3"]["same_fixed_geometry_controls_as_baseline"] is True
    assert configs["baseline"]["final_y"] == configs["band3"]["final_y"]


def test_batch_aggregates_effective_control_counts(tmp_path):
    path = make_batch(tmp_path)
    report = batch.run(path)
    assert report["complete"]
    base, variant = report["evaluation"]
    assert base["same_fixed_geometry_controls_markers"] == 2
    assert base["same_fixed_geometry_controls_pages"] == 2
    assert variant["same_fixed_geometry_controls_markers"] == 0
    assert variant["same_fixed_geometry_controls_pages"] == 0


def test_contract_exposes_branch_scope_not_global_disable():
    rows = describe_study_parameters()
    assert "not consumed by manual" in rows["separator_y_ink_safe_gap_ink_ratio"]["scope_note"]
    assert "when paddle_auto_header_rule is false" in rows["paddle_header_search_height"]["scope_note"]
    assert "not all automatic paths" in rows["separator_y_max_shift_ratio"]["scope_note"]
