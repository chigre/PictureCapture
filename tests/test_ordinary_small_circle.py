"""Low-resolution circles need a complete printed rim in an established lane."""
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from picture_capture.models import Entry
from picture_capture.ordinary.circle_prefix import _column_candidates, _lane_ring, _small_printed_ring
from picture_capture.ordinary.screened_heading import screened_heading_evidence


def _ring(size=8):
    y, x = (np.indices((size, size)) + .5) * 2 / size - 1
    delta = abs(np.hypot(x, y) - .85)
    return np.clip(255 * (delta - .025) * 4.6, 0, 255).astype(np.uint8)


@pytest.mark.parametrize("transpose", [False, True])
def test_check_actual_gray_tones_along_the_rim(transpose):
    ring = _ring()
    ring[4, 0] = 181
    patch = ring.T if transpose else ring
    assert not _lane_ring(patch)
    assert _small_printed_ring(patch)
    ring[4, 0] = 255
    assert not _small_printed_ring(patch)


@pytest.mark.parametrize("case", [
    "intact", "unsupported", "only_filled", "no_text", "inset", "punctuation", "weak",
    "other_size", "gap", "square", "letter", "solid", "partial", "filled_core",
])
def test_gray_fallback_needs_three_other_intact_circles_and_adjacent_text(case):
    gray = np.full((130, 54), 255, dtype=np.uint8)
    for y in (10, 35, 60, 85):
        gray[y:y + 8, 6:14] = _ring()
        gray[y:y + 8, 21:31] = 0
    patch = gray[85:93, 6:14]
    patch[4, 0] = 181
    kinds = {"open"}
    if case == "unsupported":
        gray[10:18] = 255
    if case == "only_filled":
        kinds = {"filled"}
    if case == "no_text":
        gray[85:93, 21:] = 255
    if case == "inset":
        gray[85:93, 8:16] = patch.copy()
        gray[85:93, 6:8] = 255
    if case == "punctuation":
        gray[88:90, 1:3] = 10
    if case == "weak":
        patch[patch < 155] = 154
    if case == "other_size":
        gray[85:96, 6:17] = _ring(11)
        gray[90, 6] = 181
    if case == "gap":
        patch[4, 0] = 255
    if case == "square":
        patch[:, [0, 7]] = 0
        patch[[0, 7]] = 0
    if case == "letter":
        patch[:, 3] = 20
    if case == "solid":
        patch[:] = 0
    if case == "partial":
        patch[2:6, :2] = 255
    if case == "filled_core":
        patch[3:5, 3:5] = 0
    matches = _column_candidates(gray, 6, 12, kinds, 3)
    assert ((85, 8) in matches) == (case == "intact")


def test_short_cross_reference_below_centered_pronunciation_is_not_a_display_entry():
    gray = np.full((540, 320), 255, dtype=np.uint8)
    # Centered pronunciation, then a short cross-reference without a
    # prefix, screen, far reference block or definition.
    gray[302:323, 145:174:3] = 0
    gray[336:355, :19:2] = 0
    gray[340:355, 29:52:3] = 0
    for y in (50, 175, 410):
        gray[y:y + 40:4, ::4] = 195
        gray[y + 4:y + 36, 4:48:3] = 0
        gray[y + 12:y + 28, 276:294:2] = 0
    markers = [Entry("", 0, y, ocr_source="ordinary_circle_prefix")
               for y in (12, 115, 244, 276, 500)]
    layout = SimpleNamespace(columns=[SimpleNamespace(left=0, right=320)],
                             body_top=0, body_bottom=540, ordinary_line_height=20,
                             transform=SimpleNamespace(kind="identity"))
    entries = screened_heading_evidence(Image.fromarray(gray), layout, markers)
    assert [e.y for e in entries] == [54, 179, 414]
