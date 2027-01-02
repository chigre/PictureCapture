"""Subpixel circle edges must never establish a marker lane by themselves."""
import numpy as np
import pytest

from picture_capture.ordinary.circle_prefix import (
    _circle_kind, _column_candidates, _faded_outline, _small_disk,
)


def _disk():
    y, x = np.indices((8, 7))
    return np.clip(255 * (np.hypot(x - 3.1, y - 3.5) - 2.9), 4, 255).astype("uint8")


def _ring():
    y, x = np.indices((9, 9))
    radius = np.hypot(x - 4, y - 4)
    return np.clip(255 * (abs(radius - 3.55) - .12), 4, 255).astype("uint8")


@pytest.mark.parametrize("case", ["edge", "white", "gap", "text", "border", "core", "joined"])
@pytest.mark.parametrize("transpose", [False, True])
def test_restore_only_a_printed_rim_with_pale_pixels(case, transpose):
    image = np.pad(_ring(), 3, constant_values=255)
    image[:, 3] = np.maximum(170, image[:, 3])
    if case == "white":
        image[:, 3] = 255
    if case == "gap":
        image[7, 3:6] = 255
    if case == "text":
        image[5:10, 6] = 20
    if case == "border":
        image = image[:-2]
    if case == "core":
        image[7, 7] = 0
    if case == "joined":
        image[7, :4] = 170
    box = (3, 4, 9, 8) if transpose else (4, 3, 8, 9)
    result = _faded_outline(image.T if transpose else image, *box)
    assert result == ((3, 3, 9, 9) if case == "edge" else None)


@pytest.mark.parametrize("case", ["fit", "hole", "rectangle", "faint", "binary", "large", "flat"])
def test_disk_fit_requires_a_dense_core_and_round_antialiased_edge(case):
    disk = _disk()
    assert _circle_kind(disk < 155) is None
    if case == "hole":
        disk[4, 3] = 230
    elif case == "rectangle":
        disk[:] = 30
    elif case == "faint":
        disk = np.maximum(80, disk)
    elif case == "binary":
        disk = np.where(disk < 155, 0, 255).astype("uint8")
    elif case == "large":
        disk = np.tile(disk, (2, 2))
    elif case == "flat":
        disk = disk[:5]
    assert _small_disk(disk) == (case == "fit")


@pytest.mark.parametrize("shape", ["filled", "open"])
@pytest.mark.parametrize("case", [
    "mixed", "missing_peer", "wrong_kind", "only_peers", "no_text", "earlier_ink", "off_lane",
])
def test_mixed_lane_needs_independent_peers_and_same_row_text(shape, case):
    gray = np.full((120, 60), 255, dtype=np.uint8)
    for y in (10, 35, 60, 85):
        gray[y:y + 9, 21:35] = 0
    gray[10:19, 6:15] = gray[35:44, 6:15] = _ring()
    y, x = np.indices((8, 8))
    gray[60:68, 6:14] = np.where(np.hypot(x - 3.5, y - 3.5) <= 4, 0, 255)
    start = 9 if case == "off_lane" else 6
    if shape == "filled":
        gray[85:93, start:start + 7] = _disk()
        if case == "only_peers":
            gray[60:69, 6:15] = _ring()
    else:
        gray[85:94, start:start + 9] = _ring()
        gray[85:94, start] = np.maximum(170, gray[85:94, start])
        if case == "only_peers":
            gray[35:44, 6:15] = gray[60:69, 6:15]
    if case == "missing_peer":
        gray[10:19] = 255
    if case == "no_text":
        gray[85:94, 21:] = 255
    if case == "earlier_ink":
        gray[88:90, 1:3] = 0
    kinds = {"filled", "open"}
    if case == "wrong_kind":
        kinds.remove(shape)
    matches = _column_candidates(gray, 6, 13, kinds, 5)
    assert sum(y == 85 for y, _ in matches) == int(case == "mixed")
