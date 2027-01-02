"""Synthetic tests of fixed-geometry offline diagnostics, never saved PDIC."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import study_existing_marker_trajectory as study


def fixture():
    gray = np.full((170, 130), 255, dtype=np.uint8)
    gray[40:61, 15:85] = 0
    gray[90:111, 15:85] = 0
    rows = [dict(id="a", lane="left", word="啁𠯩", x=15, y=32,
                 line_height=26, column_left=10, column_right=110,
                 lower_bound=0, upper_bound=170, acceptable_y=[37, 38]),
            dict(id="b", lane="left", word="second", x=15, y=82,
                 line_height=26, column_left=10, column_right=110,
                 lower_bound=0, upper_bound=170, acceptable_y=[87, 88])]
    settings = SimpleNamespace(separator_y_max_shift_ratio=.45,
        paddle_separator_search_ratio=.30, paddle_separator_safety_px=2,
        paddle_separator_roi_width_ratio=100., paddle_separator_column_margin=0,
        paddle_separator_band_radius=2)
    return gray, rows, settings


def test_real_leaf_preserves_identity_and_improves_interval_error():
    gray, rows, settings = fixture()
    old_image, old_rows, old_settings = gray.copy(), deepcopy(rows), vars(settings).copy()
    result = study.evaluate_trajectory(gray, rows, settings)
    assert result["termination"] == "fixed_point"
    assert [s["y"] for s in result["steps"]] == [[38, 88], [38, 88]]
    assert result["initial_in_range"] == 0 and result["final_in_range"] == 2
    assert [r["word"] for r in result["markers"]] == [r["word"] for r in rows]
    assert [r["cumulative_shift_px"] for r in result["markers"]] == [6, 6]
    assert np.array_equal(gray, old_image) and rows == old_rows and vars(settings) == old_settings


def test_bounded_forward_progress_and_step_cap():
    gray, rows, settings = fixture()
    settings.separator_y_max_shift_ratio = .15
    short = study.evaluate_trajectory(gray, rows, settings, max_steps=1)
    assert short["termination"] == "step_limit"
    assert [r["final_y"] for r in short["markers"]] == [36, 86]
    full = study.evaluate_trajectory(gray, rows, settings)
    assert full["termination"] == "fixed_point"
    assert [r["net_shift_px"] for r in full["markers"]] == [6, 6]


def test_collision_does_not_accept_proposed_page(monkeypatch):
    gray, rows, settings = fixture()
    rows[1]["y"] = 40
    monkeypatch.setattr(study, "refine_existing_marker_to_ink_top",
                        lambda *args, **kwargs: (36, {"reason": "fixture"}))
    result = study.evaluate_trajectory(gray, rows, settings)
    assert result["termination"] == "collision"
    assert result["steps"][0]["collision_ids"] == [["a", "b"]]
    assert [r["final_y"] for r in result["markers"]] == [32, 40]
    assert all(r["cumulative_shift_px"] == 0 for r in result["markers"])


def test_cycle_and_order_inversion_are_reported(monkeypatch):
    gray, rows, settings = fixture()
    rows[1].update(x=16, y=40)
    monkeypatch.setattr(study, "refine_existing_marker_to_ink_top",
                        lambda gray, y, *args, **kwargs: (72-y, {"reason": "fixture"}))
    result = study.evaluate_trajectory(gray, rows, settings)
    assert result["termination"] == "cycle"
    assert result["steps"][0]["inversion_ids"] == [["a", "b"]]
    assert [r["net_shift_px"] for r in result["markers"]] == [0, 0]
    assert [r["cumulative_shift_px"] for r in result["markers"]] == [16, 16]


@pytest.mark.parametrize("fault", ["duplicate_id", "duplicate_xy", "bad_interval",
                                    "bad_geometry", "bool_y", "bad_steps"])
def test_invalid_input_fails_closed(fault):
    gray, rows, settings = fixture()
    if fault == "duplicate_id":
        rows[1]["id"] = rows[0]["id"]
    elif fault == "duplicate_xy":
        rows[1]["y"] = rows[0]["y"]
    elif fault == "bad_interval":
        rows[0]["acceptable_y"] = [38, 37]
    elif fault == "bad_geometry":
        rows[0]["column_right"] = 131
    elif fault == "bool_y":
        rows[0]["y"] = True
    with pytest.raises(ValueError):
        study.evaluate_trajectory(gray, rows, settings, max_steps=0 if fault == "bad_steps" else 5)


@pytest.mark.parametrize("chosen", [-1, 65])
def test_invalid_leaf_result_fails_closed(monkeypatch, chosen):
    gray, rows, settings = fixture()
    monkeypatch.setattr(study, "refine_existing_marker_to_ink_top",
                        lambda *args, **kwargs: (chosen, {}))
    with pytest.raises(ValueError):
        study.evaluate_trajectory(gray, rows, settings)
