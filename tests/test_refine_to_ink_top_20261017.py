"""Regression: explicit PDIC refinement targets current first-row ink, not valley centre."""
from dataclasses import replace

import numpy as np
import pytest

from picture_capture.refinement.top_edge import refine_existing_marker_to_ink_top
from picture_capture.models import AppSettings
from picture_capture.ui.settings import schema


def _settings(**changes):
    settings = AppSettings()
    settings.paddle_separator_search_ratio = 0.30
    settings.separator_y_max_shift_ratio = 0.45
    settings.paddle_separator_safety_px = 2
    settings.paddle_separator_roi_width_ratio = 100.0
    settings.paddle_separator_column_margin = 0
    settings.paddle_separator_band_radius = 2
    for name, value in changes.items():
        setattr(settings, name, value)
    return settings


def _page(top=40, *, prior=None, row_height=26):
    gray = np.full((170, 130), 255, dtype=np.uint8)
    if prior is not None:
        gray[prior[0]:prior[1], 15:85] = 0
    gray[top:top + row_height - 5, 15:85] = 0
    return gray


def _refine(gray, old_y, settings=None, *, row_height=26):
    return refine_existing_marker_to_ink_top(
        gray, old_y, row_height, _settings() if settings is None else settings,
        anchor_x=15, column_left=10, column_right=110,
    )


def test_large_and_small_blank_gaps_use_same_true_ink_top_margin():
    # Neither a wide previous-line gap nor a small one should decide the
    # separator's distance to the *current* headword.
    wide = _page(40, prior=(6, 25))
    tight = _page(74, prior=(38, 59))
    assert _refine(wide, 32)[0] == 38
    assert _refine(wide, 37)[0] == 38
    assert _refine(tight, 65)[0] == 72
    assert _refine(tight, 68)[0] == 72


def test_marker_within_printed_glyph_can_move_up_to_safe_top():
    position, details = _refine(_page(40, prior=(6, 25)), 42)
    assert position == 38
    assert details["reason"] == "verified_whole_column_blank"
    assert details["ink_top"] == 40


def test_safety_distance_controls_gap_and_zero_still_never_cuts_ink():
    image = _page(40, prior=(6, 25))
    assert _refine(image, 36, _settings(paddle_separator_safety_px=4))[0] == 36
    assert _refine(image, 36, _settings(paddle_separator_safety_px=2))[0] == 38
    assert _refine(image, 36, _settings(paddle_separator_safety_px=0))[0] == 38


def test_larger_configured_clearance_tracks_real_ink_top_instead_of_sticking():
    page = _page(40, prior=(6, 25))
    # Re-running on an already-refined marker must obey newly saved settings.
    for safety_px, expected in ((2, 38), (3, 37), (6, 34), (8, 32)):
        refined, details = _refine(
            page, 38, _settings(paddle_separator_safety_px=safety_px),
        )
        assert refined == expected
        assert details["gap"] == safety_px
        assert details["ink_top"] == 40


def test_nearest_configured_safe_gap_beats_an_unnecessarily_farther_clean_row():
    page = _page(40, prior=(6, 25))
    # One isolated pixel is within the full-column admission tolerance. The
    # former score-first ranking picked a farther perfectly white Y instead.
    page[32, 96] = 0
    refined, details = _refine(
        page, 36, _settings(paddle_separator_safety_px=8),
    )
    assert refined == 32
    assert details["gap"] == 8
    assert details["whole_column_ink_score"] == 1


def test_no_ink_or_isolated_scratch_does_not_move():
    white = np.full((170, 130), 255, dtype=np.uint8)
    assert _refine(white, 35)[0] == 35
    white[40, 15:85] = 0
    value, details = _refine(white, 35)
    assert value == 35
    assert details["reason"] == "no_whole_column_blank_y"


def test_neighbouring_row_beyond_allowed_shift_is_not_used():
    distant = _page(100, prior=(10, 30))
    refined, details = _refine(distant, 48)
    assert refined == 48
    assert details["reason"] == "no_whole_column_blank_y"


def test_descender_near_headword_uses_a_local_valley_without_white_triple():
    image = _page(40, prior=(21, 38))
    position, details = _refine(image, 33)
    # The centre Y is clear but the row above still has previous-line ink.
    # A strict three-row white gate would incorrectly freeze the original Y.
    assert position == 38
    assert details["reason"] == "verified_whole_column_valley"
    assert details["gap"] == 2


def test_zero_max_shift_is_explicit_noop():
    image = _page(40)
    pos, details = _refine(
        image, 32, _settings(separator_y_max_shift_ratio=0),
    )
    assert pos == 32
    assert details["reason"] == "max_shift_zero"


def test_settings_center_explains_automatic_and_manual_scope_accurately():
    assert "字顶" in schema.SETTING_HELP["paddle_separator_safety_px"]
    assert "最大" in schema.SETTING_HELP["separator_y_max_shift_ratio"]
    assert "已有 PDIC 横线" in schema.CHECK_HELP["paddle_refine_separator_y"]
    assert "仍独立处理已有 PDIC 横线" in schema.CHECK_HELP["paddle_refine_separator_y"]
    assert len(schema.SEPARATOR_Y_CHECKS) == 1
    assert "含墨迹安全检查" in schema.SEPARATOR_Y_CHECKS[0][0]


def test_far_right_tall_character_requires_a_whiter_full_column_y():
    # The word-head anchor is blank at Y38, but another tall glyph far to
    # the right occupies Y37–39. Fixed ink_top-2 would slice that glyph.
    image = _page(40, prior=(6, 25))
    image[37:40, 96:100] = 0
    refined, details = _refine(image, 36)
    assert refined == 35
    assert details["reason"] == "verified_whole_column_blank"
    assert details["full_roi_x1"] > details["anchor_roi_x1"]
    assert details["whole_column_ink_score"] == 0
    # All three verification rows must have no black pixels across the column.
    assert not np.any(image[refined - 1:refined + 2, 10:110] < 185)


def test_no_whole_column_white_position_must_not_force_a_local_only_line():
    # A vertical extension on the far right occupies *all* feasible Y rows
    # above the detected headword. A locally blank word ROI is not enough.
    image = _page(40)
    image[26:40, 95:105] = 0
    refined, details = _refine(image, 34)
    assert refined == 34
    assert details["reason"] == "no_whole_column_blank_y"


def test_whole_column_selection_moves_up_or_down_from_saved_marker():
    image = _page(40, prior=(6, 25))
    assert _refine(image, 32)[0] == 38    # downward towards the first line
    assert _refine(image, 42)[0] == 38    # upward out of the first-line glyph


def test_full_column_whiteness_is_preferred_to_fixed_safety_offset():
    image = _page(40, prior=(6, 25))
    image[38, 96:100] = 0
    image[37, 96:100] = 0
    refined, diagnostics = _refine(image, 36)
    assert refined == 35
    assert diagnostics["gap"] == 5
    assert diagnostics["whole_column_ink_score"] == 0



def test_skewed_far_side_ink_uses_a_real_valley_and_is_idempotent():
    image = _page(40, prior=(6, 25))
    # Far-right text descenders/scan curvature: every possible near-headword
    # triple includes ink, but a clear relative trough exists at Y36--37.
    for y in range(28, 40):
        width = 5 if 35 <= y <= 38 else 16
        image[y, 92:92 + width] = 0
    refined, details = _refine(image, 32)
    assert details["reason"] == "verified_whole_column_valley"
    assert 35 <= refined <= 38
    again, repeat_details = _refine(image, refined)
    assert again == refined
    assert repeat_details["reason"] == "verified_whole_column_valley"


def test_flat_whole_column_ink_without_valley_keeps_saved_y():
    image = _page(40)
    image[27:40, 92:105] = 0
    result, details = _refine(image, 34)
    assert result == 34
    assert details["reason"] == "no_whole_column_blank_y"


def test_manual_refine_margin_is_capped_at_one_tenth_per_side():
    page = _page(40)
    _, no_margin = _refine(page, 38, _settings(paddle_separator_column_margin=0))
    _, capped = _refine(page, 38, _settings(paddle_separator_column_margin=200))
    assert (no_margin["full_roi_x0"], no_margin["full_roi_x1"]) == (10, 110)
    assert (capped["full_roi_x0"], capped["full_roi_x1"]) == (20, 100)
    assert (no_margin["anchor_roi_x0"], no_margin["anchor_roi_x1"]) == (
        capped["anchor_roi_x0"], capped["anchor_roi_x1"])


def test_manual_refine_anchor_width_does_not_change_full_column_roi():
    page = _page(40)
    _, narrow = _refine(page, 38, _settings(paddle_separator_roi_width_ratio=10))
    _, wide = _refine(page, 38, _settings(paddle_separator_roi_width_ratio=100))
    assert (narrow["anchor_roi_x0"], narrow["anchor_roi_x1"]) == (15, 27)
    assert (wide["anchor_roi_x0"], wide["anchor_roi_x1"]) == (15, 80)
    assert (narrow["full_roi_x0"], narrow["full_roi_x1"]) == (
        wide["full_roi_x0"], wide["full_roi_x1"]) == (10, 110)


def test_manual_refine_search_window_uses_larger_of_radius_and_shift():
    page = _page(40)
    _, small = _refine(page, 38, _settings(paddle_separator_search_ratio=.05))
    _, medium = _refine(page, 38, _settings(paddle_separator_search_ratio=.30))
    _, large = _refine(page, 38, _settings(paddle_separator_search_ratio=.80))
    assert (small["scan_y0"], small["scan_y1"]) == (18, 76)
    assert (medium["scan_y0"], medium["scan_y1"]) == (18, 76)
    assert (large["scan_y0"], large["scan_y1"]) == (9, 85)


def test_manual_refine_positive_band_radius_only_bridges_one_row():
    page = np.full((170, 130), 255, dtype=np.uint8)
    page[40:43, 15:85] = 0
    page[44:48, 15:85] = 0
    unchanged, no_bridge = _refine(page, 35, _settings(paddle_separator_band_radius=0))
    assert unchanged == 35
    assert no_bridge["reason"] == "no_whole_column_blank_y"
    bridged = [_refine(page, 35, _settings(paddle_separator_band_radius=r))
               for r in (1, 2, 50)]
    assert bridged[0][0] == 38
    assert bridged[0][1]["reason"] == "verified_whole_column_blank"
    assert bridged[0] == bridged[1] == bridged[2]


def test_manual_refine_candidate_respects_hard_shift_and_page_lower_bound():
    page = _page(40)
    moved, detail = _refine(page, 32, _settings(separator_y_max_shift_ratio=.15))
    assert moved == 36
    assert detail["shift"] == 4
    unchanged, detail = refine_existing_marker_to_ink_top(
        page, 40, 26, _settings(), anchor_x=15, column_left=10,
        column_right=110, lower_bound=39, upper_bound=60)
    assert unchanged == 40
    assert detail["reason"] == "no_whole_column_blank_y"


@pytest.mark.parametrize("start,proposal,threshold,reverse_threshold",
                         [(20, 16, 150, 105), (16, 20, 105, 150)])
def test_reciprocal_refinement_keeps_original_y(start, proposal, threshold,
                                                reverse_threshold):
    gray = np.full((170, 130), 255, dtype=np.uint8)
    gray[65:74, 91:110] = 150
    gray[36:59, 46:113] = 150
    gray[40:67, 77:109] = 0
    settings = _settings(paddle_separator_search_ratio=.8,
                         separator_y_max_shift_ratio=.15,
                         paddle_separator_safety_px=20,
                         paddle_separator_roi_width_ratio=10,
                         paddle_separator_column_margin=12,
                         paddle_separator_band_radius=1)
    bounds = dict(anchor_x=106, column_left=17, column_right=116,
                  lower_bound=4, upper_bound=131)
    y = start
    for _ in range(4):
        y, detail = refine_existing_marker_to_ink_top(gray, y, 30, settings, **bounds)
        assert y == start
        assert detail["reason"] == "reciprocal_move_rejected"
        assert detail["shift"] == 0
        assert detail["proposed_y"] == proposal
        assert detail["proposed_details"]["threshold"] == threshold
        assert detail["reverse_details"]["threshold"] == reverse_threshold
        assert detail["proposed_details"]["shift"] == proposal-start
        assert detail["reverse_details"]["shift"] == start-proposal


@pytest.mark.parametrize("start,expected", [(32, 38), (42, 38), (38, 38)])
def test_reciprocal_guard_retains_normal_move_or_noop(start, expected):
    page = _page(40, prior=(6, 25))
    assert _refine(page, start)[0] == expected
    assert _refine(page, expected)[0] == expected


def test_reciprocal_guard_does_not_block_bounded_forward_progress():
    page = _page(40)
    settings = _settings(separator_y_max_shift_ratio=.15)
    assert _refine(page, 32, settings)[0] == 36
    assert _refine(page, 36, settings)[0] == 38


def test_reciprocal_guard_skips_second_scan_for_noop(monkeypatch):
    from picture_capture.refinement import top_edge
    actual = top_edge._refine_existing_marker_once
    calls = []

    def record(*args, **kwargs):
        calls.append(args[1])
        return actual(*args, **kwargs)

    monkeypatch.setattr(top_edge, "_refine_existing_marker_once", record)
    page = np.full((170, 130), 255, dtype=np.uint8)
    assert _refine(page, 35)[0] == 35
    assert calls == [35]


def test_white_gate_checks_each_row_not_total_score():
    page = _page(40)
    page[37:40, 96] = 0
    y, detail = _refine(page, 36)
    assert y == 38
    assert detail['full_width_ink_tolerance'] == 1
    assert detail['whole_column_ink_score'] == 3
    assert detail['reason'] == 'verified_whole_column_blank'
    page[38, 97] = 0
    y, detail = _refine(page, 36)
    assert y == 36
    assert detail['whole_column_ink_score'] == 1


@pytest.mark.parametrize('upper,reason', [(41, 'scan_interval_too_short'), (42, 'no_whole_column_blank_y'), (60, 'verified_whole_column_blank')])
def test_candidate_scan_boundary_preserves_complete_three_row_window(upper, reason):
    y, detail = refine_existing_marker_to_ink_top(
        _page(40), 38, 26, _settings(), anchor_x=15,
        column_left=10, column_right=110, lower_bound=36, upper_bound=upper)
    assert y == 38
    assert detail['reason'] == reason
