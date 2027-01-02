"""Verify faint printed contours without treating ordinary letters as prefixes."""
import numpy as np
import pytest

from picture_capture.ordinary.circle_prefix import _column_candidates
from picture_capture.ordinary.circle_shape import _annulus, _disk, sampled_peers


def _ring(size=9, radius=3.9, stroke=1.03):
    y, x = np.indices((size, size)) - (size - 1) / 2
    ink = np.clip((stroke + 1) / 2 - abs(np.hypot(x, y) - radius), 0, 1)
    return np.rint(255 - 245 * ink).astype(np.uint8)


def _lane():
    gray = np.full((135, 66), 255, dtype=np.uint8)
    for y in (9, 34, 59):
        gray[y:y + 9, 6:15] = _ring()
        gray[y:y + 9, 19:31] = 0
    return gray


@pytest.mark.parametrize("case", [
    "faded", "missing", "no_text", "too_few", "wrong_kind", "single_kind", "inset",
    "noise", "wrong_diameter", "line", "unrelated", "weak",
])
def test_split_loop_requires_dark_peers_and_real_print_between_fragments(case):
    gray = _lane()
    # A pale scan column splits the last marker into two disconnected pieces.
    gray[59:68, 8] = np.maximum(180, gray[59:68, 8])
    kinds = {"filled", "open"}
    if case == "missing":
        gray[59:68, 8] = 255
    elif case == "no_text":
        gray[59:68, 19:] = 255
    elif case == "too_few":
        gray[9:18] = 255
    elif case == "wrong_kind":
        kinds.remove("open")
    elif case == "single_kind":
        kinds.remove("filled")
    elif case == "inset":
        gray[59:68] = np.roll(gray[59:68], 3, axis=1)
    elif case == "noise":
        gray[61:65, 1:3] = 0
    elif case == "wrong_diameter":
        gray[59:68, 6:15] = 255
        gray[59:66, 6:13] = _ring(7, 2.7)
    elif case == "line":
        gray[63, 6:16] = 0
    elif case == "unrelated":
        gray[62:65, 10:12] = 20
    elif case == "weak":
        gray[59:68, 6:15] = np.maximum(150, gray[59:68, 6:15])
    expected = [(9, 9), (34, 9), (59, 9)] if case == "faded" else []
    assert _column_candidates(gray, 6, 13, kinds, 5) == expected


@pytest.mark.parametrize("case", ["valid", "tiny", "no_anchor", "repeated", "spaced", "border"])
def test_weak_rings_cannot_vote_twice_or_borrow_another_column(case):
    gray = _lane()
    strong = [(6, 9, 9, 9, "filled")]
    boxes = [(6, y, 9, 9) for y in (34, 59, 84)]
    gray[84:93, 6:15] = _ring()
    pitch = 13
    if case == "tiny":
        pitch = 9
    elif case == "no_anchor":
        strong.clear()
    elif case == "repeated":
        boxes[2] = boxes[0]
    elif case == "spaced":
        strong[0] = (16, 9, 9, 9, "filled")
    elif case == "border":
        boxes[2] = (6, 126, 9, 9)
    assert bool(sampled_peers(gray, pitch, strong, boxes)) == (case == "valid")


@pytest.mark.parametrize("case", [
    "intact", "scratch", "no_peers", "white_cut", "hollow", "corner", "flat", "faint", "missing",
])
def test_dense_circle_fit_allows_a_light_scratch_only_with_solid_witnesses(case):
    y, x = np.indices((11, 11)) - 5
    ink = .97 * np.clip(4.25 - np.hypot(x, y), 0, 1)
    if case in ("scratch", "white_cut", "no_peers"):
        ink[(x == 2) & (abs(y) < 3)] = 0 if case == "white_cut" else .46
    elif case == "hollow":
        ink[5, 5] = 0
    elif case == "corner":
        ink[:3, :3] = 1
    elif case == "flat":
        ink[abs(y) > 2] = 0
    elif case == "faint":
        ink *= .7
    elif case == "missing":
        ink[:] = 0
    assert _disk(ink, 14, 2 if case == "no_peers" else 3) == (case in ("intact", "scratch"))


@pytest.mark.parametrize("case", ["round", "open", "dot", "small", "thick", "blank"])
def test_ring_fit_requires_a_clear_center_and_complete_rim(case):
    gray = _ring(11, 4.1)
    if case == "open":
        gray[4:7, :4] = 255
    elif case == "dot":
        gray[5, 5] = 128
    elif case == "small":
        gray = _ring(11, 3)
    elif case == "thick":
        gray = _ring(11, 4, 2.1)
    elif case == "blank":
        gray[:] = 255
    assert _annulus((255. - gray) / 255, 13) == (case == "round")


def test_small_o_at_line_start_cannot_use_the_full_size_marker_lane():
    gray = _lane()
    gray[84:91, 6:13] = _ring(7, 3)
    gray[84:91, 15:37] = 0
    matches = _column_candidates(gray, 6, 13, {"filled", "open"}, 5)
    assert matches == [(9, 9), (34, 9), (59, 9)]


@pytest.mark.parametrize("case", ["uneven", "tilted", "interrupted"])
def test_diagonal_dark_core_needs_a_complete_grayscale_rim(case):
    gray = np.full((150, 70), 255, dtype=np.uint8)
    y, x = np.indices((12, 11))
    y, x = y - 5.5, x - 5
    for top in (10, 40, 70, 100):
        shear = .4 if top == 100 and case == "tilted" else 0
        distance = np.hypot(x + shear * y, .94 * y)
        mark = np.rint(255 - 230 * np.clip(1.2 - abs(distance - 4.8), 0, 1))
        if top == 100:
            # One diagonal is feathery, the other remains dark.
            mark[x * y < 0] = np.maximum(mark[x * y < 0], 125)
            if case == "interrupted":
                mark[:4, 1:5] = 255
        gray[top:top + 12, 6:17] = mark
        gray[top:top + 12, 20:50] = 0
    matches = _column_candidates(gray, 6, 15, {"filled", "open"}, 5)
    assert matches == [(10, 12), (40, 12), (70, 12)] + ([(100, 12)] if case == "uneven" else [])
