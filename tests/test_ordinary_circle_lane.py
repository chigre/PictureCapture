"""A mixed marker page can have both stacked prose and genuine display type."""
from types import SimpleNamespace

import numpy as np
import pytest

from picture_capture.models import Entry
from picture_capture.ordinary import circle_lane


@pytest.mark.parametrize("widths", [(42, 200), (200, 42), (200, 200), (200, 200, 42)])
def test_stacked_lines_may_contain_a_short_wrap(widths):
    ink = np.zeros((100, 250), dtype=bool)
    ink[:, 0] = True  # outside the widened column's semantic start
    for i, width in enumerate(widths):
        ink[8 + i * 21:24 + i * 21, 10:10 + width] = True
        ink[9 + i * 21:23 + i * 21:2, 10:43] = False
    box = (10, 8, 55, 24 + 21 * (len(widths) - 1))
    assert circle_lane.stacked_text(ink, box, 10, 20)


@pytest.mark.parametrize("case", [
    "crossbar", "solid", "short", "offset", "separated", "tiny", "narrow", "late",
])
def test_stacked_text_requires_a_full_gap_and_aligned_body_ink(case):
    ink = np.zeros((100, 250), dtype=bool)
    ink[10:26, 10:221] = ink[31:47, 10:221] = True
    ink[10:47:2, 10:43] = False
    box = (10, 10, 55, 47)
    if case == "crossbar":
        ink[25:32, 14] = True
    elif case == "solid":
        ink[10:26, 10:45] = True
    elif case == "short":
        ink[:, 56:] = False
    elif case == "offset":
        ink[31:47, 10:24] = False
    elif case == "separated":
        ink[31:] = False
        ink[45:61, 10:221:2] = True
        box = (10, 10, 55, 61)
    elif case == "tiny":
        ink[31:41] = False
    elif case == "narrow":
        box = (10, 10, 30, 47)
    else:
        box = (32, 10, 70, 47)
    assert not circle_lane.stacked_text(ink, box, 10, 20)


@pytest.mark.parametrize("case", [
    "same", "different_column", "unconfirmed", "adjacent", "oversized", "other_source",
])
def test_only_confirmed_isolated_layout_rows_survive_the_fragment_veto(monkeypatch, case):
    layout = SimpleNamespace(ordinary_line_height=20)
    first = Entry("", 52, 55)
    last = Entry("", 52, 114 if case == "adjacent" else 150)
    removed = Entry("", 52, 100, ocr_source="page_understanding:ordinary_layout_role")
    if case == "oversized":
        removed.ocr_oversized_cjk = True
    if case == "other_source":
        removed.ocr_source = "other"
    circle = Entry("", 352 if case == "different_column" else 52,
                   106 if case == "unconfirmed" else 95)
    monkeypatch.setattr(circle_lane, "recover_circle_prefixes", lambda *args: [circle])
    before = [first, removed, last]
    kept = [first, last]
    result = circle_lane.preserve_circle_rows(before, kept, None, layout, None)
    assert list(map(id, result)) == list(map(id, before if case == "same" else kept))
    assert len(kept) == 2


def test_no_second_scan_when_nothing_was_suppressed(monkeypatch):
    monkeypatch.setattr(circle_lane, "recover_circle_prefixes", lambda *args: pytest.fail("rescanned"))
    kept = [Entry("", 20, 10)]
    assert circle_lane.preserve_circle_rows(kept, kept, None, None, None) is kept


@pytest.mark.parametrize("short_first", [True, False])
def test_split_continuation_requires_ink_on_both_sides_of_an_empty_gap(short_first):
    ink = np.zeros((60, 240), dtype=bool)
    ink[10:23, 5:235] = ink[26:39, 5:235] = True
    ink[10:39:2, 6:42] = False
    if short_first:
        ink[10:23, 58:] = False
        box = (22, 10, 52, 39)
    else:
        ink[26:39, 20:] = False
        box = (5, 10, 26, 39)
    assert circle_lane.stacked_text(ink, box, 5, 14)
    ink[22:27, 10] = True
    assert not circle_lane.stacked_text(ink, box, 5, 14)
