"""Protect mixed marker lanes without globally disabling crossing corrections."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.models import Entry
from picture_capture.ordinary import heading_alignment as alignment
from picture_capture.proofreading.classification import (
    get_entry_classification, register_entry_classification,
)


@pytest.mark.parametrize("case", [
    "conflict", "few", "minority", "wrong_column", "inconclusive", "shift_better", "adjacent",
])
def test_configured_marks_need_strong_contrary_evidence_before_veto(monkeypatch, case):
    original = [Entry("", 30, y) for y in range(100, 700, 60)]
    shifted = [replace(e, y=e.y - 20) for e in original]
    marks = [replace(e, y=e.y + 3) for e in original]
    if case == "few":
        marks = marks[:4]
    if case == "minority":
        original.extend(Entry("", 280, y) for y in range(30, 900, 40))
        shifted = [replace(e, y=e.y - 20) for e in original]
    if case == "wrong_column":
        marks = [replace(e, x=200) for e in marks]
    if case == "inconclusive":
        marks[:3] = shifted[:3]
    if case == "shift_better":
        marks = shifted
    if case == "adjacent":
        shifted = [replace(e, y=e.y - 60) for e in original]
    monkeypatch.setattr(alignment, "recover_circle_prefixes", lambda *args: marks)
    layout = SimpleNamespace(ordinary_line_height=20)
    veto = alignment.circle_lane_contradicts_shift(None, layout, None, original, shifted)
    assert veto == (case == "conflict")


def _fixture():
    gray = np.full((310, 390), 255, dtype=np.uint8)
    band = gray[130:180, 40:340]
    band[:12, :100:5] = 160
    band[12:48, 8:42] = 45
    band[15:48, 55:90] = 35
    band[25:45, 255:268] = 10
    band[25:45, 274:285] = 10
    rows = [
        SimpleNamespace(y0=100, y1=125, role="entry", anchor_width=8),
        SimpleNamespace(y0=125, y1=150, role="body", anchor_width=32),
    ]
    col = SimpleNamespace(left=40, right=340, lines=rows)
    layout = SimpleNamespace(columns=[col], body_top=30, ordinary_line_height=20,
                             transform=SimpleNamespace(kind="identity"))
    heading = Entry("", 40, 128, ocr_source="page_understanding:ordinary_layout_role",
                    ocr_oversized_cjk=True, ocr_single_cjk=True, ocr_visual_run_height=50)
    entries = [Entry("", 40, 50), heading, Entry("", 40, 240)]
    return gray, layout, entries


def test_only_the_split_row_moves_with_its_classification_and_only_once():
    gray, layout, entries = _fixture()
    image = Image.fromarray(gray)
    meta = register_entry_classification(entries[1], entry_scale="oversized", detected_head_height=50)
    result = alignment.align_split_headings(image, layout, entries)
    assert result[0] is entries[0] and result[2] is entries[2]
    assert result[1].y == 141 and entries[1].y == 128
    assert get_entry_classification(result[1]) == meta
    assert alignment.align_split_headings(image, layout, result) is result


@pytest.mark.parametrize("case", [
    "manual", "override", "word", "source", "small", "rotated", "few", "nearby", "gap",
    "two_entries", "wide", "narrow", "clean", "dark_accent", "fused", "rule", "no_reference",
    "different_baseline", "no_texture", "already_aligned", "cut_off", "other_column",
])
def test_ambiguous_ink_and_protected_entries_never_move(case):
    gray, layout, entries = _fixture()
    first, second = layout.columns[0].lines
    band = gray[130:180, 40:340]
    if case == "manual":
        entries[1].manually_selected = True
    if case == "override":
        register_entry_classification(entries[1], entry_scale="regular", manual_override=True)
    if case == "word":
        entries[1].word = "preserve"
    if case == "source":
        entries[1].ocr_source = "ordinary_bracket_pair"
    if case == "small":
        entries[1].ocr_oversized_cjk = False
    if case == "rotated":
        layout.transform.kind = "vertical-rl"
    if case == "few":
        entries.pop()
    if case == "nearby":
        entries.append(Entry("", 40, 160, manually_selected=True))
    if case == "gap":
        first.y1 -= 4
    if case == "two_entries":
        second.role = "entry"
    if case == "wide":
        first.anchor_width = 52
    if case == "narrow":
        second.anchor_width = 12
    if case == "clean":
        band[:12, :] = 255
    if case == "dark_accent":
        band[2:6, 60:70] = 0
    if case == "fused":
        band[30, 40:60] = 0
    if case == "rule":
        band[:, 30:31] = 0
    if case == "no_reference":
        band[:, 230:] = 255
    if case == "different_baseline":
        band[40:, 55:90] = 255
    if case == "no_texture":
        band[:12, :] = 212
    if case == "already_aligned":
        entries[1].y = 140
    if case == "cut_off":
        gray = gray[:, :305]
    if case == "other_column":
        entries[1].x = 100
    assert alignment.align_split_headings(Image.fromarray(gray), layout, entries) is entries


@pytest.mark.parametrize("case", ["neighbour", "unrelated", "distant", "marked", "accent"])
def test_regular_split_rows_need_a_nearby_oversized_witness_in_the_same_lane(case):
    gray, layout, entries = _fixture()
    entries[1].ocr_oversized_cjk = False
    entries[0].ocr_oversized_cjk = True
    entries[0].ocr_source = entries[1].ocr_source
    # Two detached strokes whose boxes overlap, plus right-side screen ink.
    band = gray[130:180, 40:340]
    band[:12, :] = 255
    band[:12, 155::3] = 155
    band[12:48, 8:42] = 255
    band[12:20, 8:42] = 0
    band[12:40, 8:15] = 0
    band[25:48, 21:42] = 0
    if case == "unrelated":
        entries[0].ocr_source = "ordinary_bracket_pair"
    if case == "distant":
        entries[0].y = 5
    if case == "marked":
        entries[0].manually_selected = True
    if case == "accent":
        band[3:6, 14:16] = 0
    result = alignment.align_split_headings(Image.fromarray(gray), layout, entries)
    assert result[1].y == (141 if case == "neighbour" else 128)


@pytest.mark.parametrize("lower_promoted", [False, True])
@pytest.mark.parametrize("case", [
    "confirmed", "small", "missing", "distant", "manual", "override", "other_source",
    "different_lane", "accent", "adjacent_ink", "name",
])
def test_bracketing_display_geometry_can_locate_either_slice_of_a_label(case, lower_promoted):
    gray, layout, entries = _fixture()
    col = layout.columns[0]
    upper, lower = col.lines
    if lower_promoted:
        upper.role, lower.role = "body", "entry"
        entries[1].y = 155
    entries[1].ocr_oversized_cjk = False
    entries[0].ocr_source = entries[2].ocr_source = entries[1].ocr_source
    col.lines.insert(0, SimpleNamespace(y0=20, y1=54, role="entry", anchor_width=30))
    col.lines.append(SimpleNamespace(y0=210, y1=244, role="entry", anchor_width=31))
    gray[132:136, 40:43] = 30  # separated from the leading print by five pixels
    if case == "small":
        col.lines[-1].y1 = 233
    elif case == "missing":
        col.lines[-1].role = "body"
    elif case == "distant":
        col.lines[-1].y0, col.lines[-1].y1, entries[-1].y = 280, 314, 310
    elif case == "manual":
        entries[-1].manually_selected = True
    elif case == "override":
        register_entry_classification(entries[0], manual_override=True)
    elif case == "other_source":
        entries[0].ocr_source = "other"
    elif case == "different_lane":
        entries.append(Entry("", 40, 30))
        entries[0].x = 340
    elif case == "accent":
        gray[133:137, 60:66] = 0
    elif case == "adjacent_ink":
        gray[135:140, 43:47] = 10
    elif case == "name":
        entries[1].word = "kept"
    image = Image.fromarray(gray)
    result = alignment.align_split_headings(image, layout, entries)
    if case == "confirmed":
        assert result[1].y == 141
        assert result[0] is entries[0] and result[-1] is entries[-1]
        assert alignment.align_split_headings(image, layout, result) is result
    else:
        assert result is entries


@pytest.mark.parametrize("case", ["three", "gap", "next_entry", "weak", "manual", "second_marker"])
def test_three_touching_slices_require_one_confirmed_display_heading(case):
    gray, layout, entries = _fixture()
    upper, middle = layout.columns[0].lines
    upper.y1 = middle.y0 = 117
    middle.y1 = 133
    tail = SimpleNamespace(y0=133, y1=150, role="body", anchor_width=28)
    layout.columns[0].lines.append(tail)
    if case == "gap":
        tail.y0 += 1
    if case == "next_entry":
        tail.role = "entry"
    if case == "weak":
        tail.anchor_width = 5
    if case == "manual":
        register_entry_classification(entries[1], manual_override=True)
    if case == "second_marker":
        entries.append(Entry("", 40, 166))
    result = alignment.align_split_headings(Image.fromarray(gray), layout, entries)
    assert result[1].y == (141 if case == "three" else 128)
    assert entries[1].y == 128
