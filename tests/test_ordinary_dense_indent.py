"""Do not confuse repeated printed initials with detachable markers."""
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.models import Entry
from picture_capture.ordinary.indent_evidence import reconcile_indent_entries
from picture_capture.proofreading.classification import register_entry_classification


def _column(starts, entries, body=60):
    gray = np.full((len(starts) * 40 + 80, 650), 255, dtype=np.uint8)
    lines = []
    markers = []
    for i, x in enumerate(starts):
        y = 50 + i * 40
        for u in range(100 + x, 300 + x, 10):
            gray[y + 2:y + 25, u:u + 7] = 0
        lines.append(SimpleNamespace(
            y0=y - 30, y1=y, role="entry" if i in entries else "body",
            first_x=x, anchor_x=x + 20 if x == 0 else x, anchor_height=25,
            anchor_width=40, has_small_prefix=x == 0,
        ))
        if i in entries:
            markers.append(Entry("", 100, y - 3, ocr_source="page_understanding:ordinary_layout_role"))
    col = SimpleNamespace(left=100, right=620, lines=lines,
                          entry_modes=[SimpleNamespace(support=len(entries), center=0)],
                          body_mode=SimpleNamespace(support=18, center=body))
    layout = SimpleNamespace(columns=[col], body_top=30, ordinary_line_height=30,
                             indent_type="body", transform=SimpleNamespace(kind="identity"))
    return gray, layout, markers


@pytest.mark.parametrize("case", [
    "dense", "no_inner", "no_prefix", "normal_mode", "manual", "override", "text",
    "wrong_indent", "rotated", "unrelated", "duplicate", "touching", "single_dot",
])
def test_lost_outer_lane_requires_print_agreement_and_automatic_witnesses(case):
    starts = [34 if i % 5 == 0 else 0 for i in range(30)]
    gray, layout, markers = _column(starts, [1, 3, 6, 9, 14])
    col = layout.columns[0]
    target = 50 + 23 * 40
    if case == "no_inner":
        for r in col.lines:
            if r.first_x:
                r.first_x = 60
    elif case == "no_prefix":
        for r in col.lines:
            r.has_small_prefix = False
    elif case == "normal_mode":
        col.body_mode.center = 35
    elif case == "manual":
        markers[0].manually_selected = True
    elif case == "override":
        register_entry_classification(markers[0], manual_override=True)
    elif case == "text":
        markers[0].word = "keep"
    elif case == "wrong_indent":
        layout.indent_type = "entry"
    elif case == "rotated":
        layout.transform.kind = "vertical"
    elif case == "unrelated":
        gray[target:target + 30] = np.roll(gray[target:target + 30], 4, axis=1)
    elif case == "duplicate":
        markers.append(Entry("keep", 100, target + 2))
    elif case == "touching":
        gray[target - 1, 102] = 0
    elif case == "single_dot":
        gray[target:target + 30, 111:] = 255
    im = Image.fromarray(gray)
    result = reconcile_indent_entries(im, layout, markers)
    assert all(a is b for a, b in zip(result, markers))
    recovered = [e.y for e in result if e.ocr_source == "ordinary_bold_indent"]
    assert (target - 1 in recovered) == (case == "dense")
    if case == "dense":
        assert len(recovered) == 19
        assert all(e.x == 100 and e.y < im.height for e in result)
        assert reconcile_indent_entries(im, layout, result) == result


@pytest.mark.parametrize("foot", [True, False])
@pytest.mark.parametrize("case", [
    "dust", "visible_head", "no_context", "short", "wide", "shifted", "override", "edited", "text",
])
def test_inset_continuation_with_empty_outer_lane_protects_real_markers(foot, case):
    starts = [0] * 12 + [33, 33] + ([] if foot else [0])
    gray, layout, markers = _column(starts, set(range(len(starts))) - {12}, 33)
    col = layout.columns[0]
    row = col.lines[13]
    row.first_x, row.has_small_prefix = (15, True) if foot else (-48, False)
    row.anchor_width, row.anchor_height = 6, 29
    target = 50 + 13 * 40
    gray[target:target + 30, 133:139] = 0
    if foot:
        gray[target + 24:target + 27, 115:118] = 0
    else:
        gray[target:target + 6, 52:57] = 0
    marker = markers[12]
    if case == "visible_head":
        gray[target + 5:target + 13, 100:108] = 0
    elif case == "no_context":
        col.lines[11].role = "body"
    elif case == "short":
        gray[target:target + 10, 133:145] = 255
    elif case == "wide":
        row.anchor_width = 22
    elif case == "shifted":
        col.lines[12].first_x = 17
    elif case == "override":
        register_entry_classification(marker, manual_override=True)
    elif case == "edited":
        marker.manually_selected = True
    elif case == "text":
        marker.word = "protected"
    result = reconcile_indent_entries(Image.fromarray(gray), layout, markers)
    expected = [e for e in markers if case != "dust" or e is not marker]
    assert result == expected


@pytest.mark.parametrize("case", [
    "match", "different", "touched", "manual", "override", "word", "unconfirmed",
    "overlap", "no_inset", "no_prefix", "no_indent", "second_mode", "gap",
    "other_column", "ordinary_initial", "short", "weak_inset", "margin",
])
def test_repeated_initial_with_one_inset_line_between_confirmed_heads(case):
    # The estimator has moved the anchor into the middle of the printed word.
    starts = [-5] * 8 + [31] + [-4] * 6
    gray, layout, markers = _column(starts, set(range(15)) - {7, 8}, 36)
    col = layout.columns[0]
    for r in col.lines:
        if r.first_x < 0:
            r.has_small_prefix = True
            r.anchor_x = 48
    row = col.lines[7]
    target = 50 + 7 * 40
    if case == "different":
        gray[target:target + 30] = np.roll(gray[target:target + 30], 4, axis=1)
    elif case == "touched":
        gray[target - 1, 100] = 0
    elif case == "manual":
        markers[6].manually_selected = True
    elif case == "override":
        register_entry_classification(markers[7], manual_override=True)
    elif case == "word":
        markers[5].word = "edited"
    elif case == "unconfirmed":
        markers.pop(6)
    elif case == "overlap":
        markers.append(Entry("keep", 100, target + 5))
    elif case == "no_inset":
        col.lines[8].first_x = 0
    elif case == "no_prefix":
        row.has_small_prefix = False
    elif case == "no_indent":
        col.body_mode.center = 10
    elif case == "second_mode":
        col.entry_modes.append(SimpleNamespace(support=8, center=15))
    elif case == "gap":
        col.lines[8].y0 += 8
    elif case == "other_column":
        markers[7].x = 40
    elif case == "ordinary_initial":
        row.anchor_x = 0
    elif case == "short":
        gray[target:target + 30, 120:] = 255
    elif case == "weak_inset":
        col.lines[8].role = "unknown"
    elif case == "margin":
        col.left = 2
        for marker in markers:
            marker.x = 2
    image = Image.fromarray(gray)
    result = reconcile_indent_entries(image, layout, markers)
    if case != "match":
        assert result is markers
    else:
        assert result[:-1] == markers
        assert (result[-1].x, result[-1].y) == (100, target - 1)
        assert reconcile_indent_entries(image, layout, result) is result


@pytest.mark.parametrize("prev_body", [True, False])
@pytest.mark.parametrize("case", [
    "fleck", "dot_at_head", "wide", "dash", "colon", "aligned_mark", "text",
    "override", "manual", "symbol", "shifted", "no_next", "no_inset", "gap",
    "small", "multiple_modes", "unstable", "empty", "repeat",
])
def test_fleck_outside_head_lane_requires_independent_inset_text(prev_body, case):
    starts = [0] * 12 + [34 if prev_body else 0, 34, 35, 34]
    heads = set(range(14)) - ({12} if prev_body else set())
    gray, layout, markers = _column(starts, heads, 34)
    col = layout.columns[0]
    row = col.lines[13]
    row.has_small_prefix = not prev_body
    row.anchor_x = 34 if prev_body else 110
    target = 50 + 13 * 40
    row.first_x = 0 if case == "dot_at_head" else -10
    x = col.left + row.first_x
    gray[target + 17:target + 20, x:x + 3] = 0
    marker = markers[-1]
    if case == "wide":
        gray[target + 14:target + 22, x:x + 8] = 0
    elif case == "dash":
        gray[target + 17, x:x + 10] = 0
    elif case == "colon":
        gray[target + 8:target + 11, x:x + 3] = 0
    elif case == "aligned_mark":
        gray[target + 12:target + 15, 100:103] = 0
    elif case == "text":
        marker.word = "edited"
    elif case == "override":
        register_entry_classification(marker, manual_override=True)
    elif case == "manual":
        marker.manually_selected = True
    elif case == "symbol":
        marker.ocr_source = "symbol"
    elif case == "shifted":
        gray[target:target + 30, 120:] = np.roll(gray[target:target + 30, 120:], 10, axis=1)
    elif case == "no_next":
        col.lines = col.lines[:14]
    elif case == "no_inset":
        col.lines[14].first_x = 0
    elif case == "gap":
        col.lines[14].y0 += 10
    elif case == "small":
        layout.ordinary_line_height = 16
    elif case == "multiple_modes":
        col.entry_modes.append(SimpleNamespace(support=9, center=-10))
    elif case == "unstable":
        col.body_mode.support = 6
    elif case == "empty":
        gray[target:target + 30, 120:] = 255
    elif case == "repeat":
        col.lines[3].first_x = row.first_x
        gray[50 + 3 * 40:80 + 3 * 40] = gray[target:target + 30]
    result = reconcile_indent_entries(Image.fromarray(gray), layout, markers)
    if case == "fleck":
        assert result == markers[:-1]
    else:
        assert result is markers


@pytest.mark.parametrize("pair", [True, False])
@pytest.mark.parametrize("case", [
    "aligned", "drift", "wide_gap", "narrow", "orphan", "pencil", "body_ink",
    "manual", "same_position", "other_print", "different_pair", "weak", "another_mode",
])
def test_short_outer_gap_recovered_as_a_unit_only_with_independent_print_support(pair, case):
    starts = [0] * 24
    outer = [10, 11] if pair else [10]
    starts[12] = 34
    gray, layout, entries = _column(starts, set(range(24)) - {*outer, 12}, body=34)
    col = layout.columns[0]
    for row in col.lines:
        row.anchor_x = row.first_x
        row.has_small_prefix = False
        row.anchor_width = 70
    col.lines[9].has_small_prefix = col.lines[11 if not pair else 13].has_small_prefix = True
    target = 450
    if case == "drift":
        col.lines[10].first_x = 18
    elif case == "wide_gap":
        col.lines[10].y0 += 9
    elif case == "narrow":
        col.lines[10].anchor_width = 12
    elif case == "orphan":
        col.lines[9].role = "unknown"
    elif case == "pencil":
        gray[target - 2:target, 100:105] = 0
    elif case == "body_ink":
        gray[target:target + 30, :134] = 255
    elif case == "manual":
        register_entry_classification(entries[9], manual_override=True)
    elif case == "same_position":
        entries.append(Entry("retained", 100, target - 4))
    elif case == "other_print":
        gray[target:target + 30] = np.roll(gray[target:target + 30], 5, axis=1)
    elif case == "different_pair":
        gray[target + 40:target + 70] = np.roll(gray[target + 40:target + 70], 5, axis=1)
    elif case == "weak":
        col.body_mode.support = 6
    elif case == "another_mode":
        col.entry_modes.append(SimpleNamespace(center=15, support=9))
    image = Image.fromarray(gray)
    result = reconcile_indent_entries(image, layout, entries)
    if case == "aligned":
        assert [e.y for e in result[len(entries):]] == [50 + 40 * i - 1 for i in outer]
        assert reconcile_indent_entries(image, layout, result) is result
    else:
        assert result is entries


@pytest.mark.parametrize("position", ["last", "high", "split"])
@pytest.mark.parametrize("case", [
    "dirt", "word", "manual", "stroke", "aligned", "dash", "dot", "wrong_anchor",
    "wide_space", "touches", "inset_shift", "body_missing", "other_mode",
])
def test_tiny_margin_fragment_needs_body_alignment_and_clean_surroundings(position, case):
    last = position == "last"
    starts = [0] * 12 + [34, 34, 0 if last else 34]
    gray, layout, entries = _column(starts, set(range(15)) - ({12} if last else {12, 14}), 34)
    col = layout.columns[0]
    row = col.lines[13]
    row.anchor_width, row.anchor_height = 25, 28
    row.has_small_prefix = not last
    row.first_x = {"last": -24, "high": 10, "split": 4}[position]
    x, y = 100 + row.first_x, 570
    t = y + (14 if last else 2)
    gray[t:t + 3, x:x + 2] = 0
    gray[t + 2, x + 2] = 0
    if position == "split":
        gray[y + 16:y + 18, x + 12] = 105
    if case == "word":
        entries[12].word = "preserve"
    elif case == "manual":
        entries[12].manually_selected = True
    elif case == "stroke":
        gray[t:t + 8, x:x + 3] = 0
    elif case == "aligned":
        gray[y + 12:y + 16, 100:105] = 0
    elif case == "dash":
        gray[t, x:x + 9] = 0
    elif case == "dot":
        gray[t:t + 4, x:x + 4] = 0
    elif case == "wrong_anchor":
        row.anchor_x = 5
    elif case == "wide_space":
        col.lines[12].y1 -= 15
    elif case == "touches":
        gray[y - 1:y + 1, x:x + 3] = 0
    elif case == "inset_shift":
        col.lines[12].first_x = 11
    elif case == "body_missing":
        gray[y:y + 30, 133:] = 255
    elif case == "other_mode":
        col.entry_modes.append(SimpleNamespace(support=8, center=-15))
    result = reconcile_indent_entries(Image.fromarray(gray), layout, entries)
    if case == "dirt":
        assert result == entries[:12] + entries[13:]
    else:
        assert result is entries


@pytest.mark.parametrize("case", [
    "match", "all_prose", "no_inset", "no_prefix", "no_print", "sparse", "misaligned",
    "shift", "mixed_font", "manual", "text", "override", "wrong_source", "body_only",
    "inset_ink", "repeated_prose", "overlaid", "damaged", "ambiguous", "rotated", "bad_width", "partial", "edge", "overlap",
])
def test_depleted_column_requires_two_lanes_and_repeated_adjacent_print(case):
    starts = [34 if i % 5 == 0 else 0 for i in range(40)]
    heads = {i for i in range(40) if starts[i] == 0}
    gray, layout, markers = _column(starts, heads, 34)
    source = layout.columns[0]
    target = deepcopy(source)
    target.left += 650
    target.right += 650
    target.body_mode.center = 0
    target.body_mode.support = len(heads)
    target.entry_modes = []
    layout.columns.append(target)
    for row in target.lines:
        row.role = "body"
    gray = np.tile(gray, (1, 2))
    for i, x in enumerate(starts):
        if x:
            gray[50 + 40 * i:80 + 40 * i, 650:] = 255
            gray[52 + 40 * i:78 + 40 * i, 784:920:6] = 0
    if case == "all_prose":
        for r in target.lines:
            r.first_x = 34
    elif case == "no_inset":
        for r in target.lines:
            r.first_x = 0
    elif case == "no_prefix":
        for r in target.lines:
            r.has_small_prefix = False
    elif case == "no_print":
        gray[:, 650:] = 255
    elif case == "sparse":
        target.lines = target.lines[:14]
    elif case == "misaligned":
        target.body_mode.center = 34
    elif case == "shift":
        gray[:, 650:] = np.roll(gray[:, 650:], 4, axis=1)
    elif case == "mixed_font":
        for i in sorted(heads)[:18]:
            y = 50 + 40 * i
            gray[y:y + 30, 650:] = np.roll(gray[y:y + 30, 650:], 4, axis=1)
    elif case in ("manual", "text", "override", "wrong_source"):
        for e in markers[2:]:
            if case == "manual":
                e.manually_selected = True
            elif case == "text":
                e.word = "preserve"
            elif case == "override":
                register_entry_classification(e, manual_override=True)
            else:
                e.ocr_source = "manual"
    elif case == "body_only":
        source.entry_modes = []
    elif case == "inset_ink":
        source.body_mode.center = 20
    elif case == "repeated_prose":
        gray[50:80, 650:] = gray[90:120, 650:]
        gray[50:80, 650:] = np.roll(gray[50:80, 650:], 34, axis=1)
    elif case == "overlaid":
        target.lines[6].y1 += 14
    elif case == "damaged":
        gray[50:80, 650:] = 255
    elif case == "ambiguous":
        target.entry_modes = source.entry_modes
    elif case == "rotated":
        layout.transform.kind = "vertical"
    elif case == "bad_width":
        target.right -= 200
    elif case == "partial":
        markers.append(Entry("edited", target.left, 90))
    elif case == "edge":
        target.left += 500
        target.right += 500
    elif case == "overlap":
        markers.append(Entry("edited", target.left + 8, 90))
    image = Image.fromarray(gray)
    result = reconcile_indent_entries(image, layout, markers)
    if case == "match":
        assert result[:len(markers)] == markers
        assert [(e.x, e.y) for e in result[len(markers):]] == [
            (target.left, 49 + i * 40) for i in sorted(heads)
        ]
        assert reconcile_indent_entries(image, layout, result) is result
    else:
        assert result is markers


@pytest.mark.parametrize("case", [
    "triple", "broken_tip", "different", "tall_mark", "touching", "unconfirmed",
    "overlap", "long", "no_inset", "no_support", "wrong_width", "no_print",
])
def test_resampled_outer_run_needs_independent_evidence_for_each_row(case):
    starts = [34] * 6 + [0] * 14 + [34] * 6
    heads = set(range(6, 20)) - {11, 12, 13}
    if case == "long":
        heads.remove(14)
    gray, layout, entries = _column(starts, heads, 34)
    col = layout.columns[0]
    col.entry_modes[0].center = 9
    col.body_mode.center = 38
    # A two-pixel tip still connected to the word, then a disconnected
    # stain just outside the next start. Neither changes the physical line.
    first = 50 + 40 * 11
    gray[first - 1:first + 3, 122:124] = 0
    last = first + 80
    gray[last + 5:last + 8, 97] = 0
    col.lines[13].first_x = -3
    if case == "broken_tip":
        gray[first:first + 2, 122:124] = 255
    elif case == "different":
        gray[last:last + 30, 100:] = np.roll(gray[last:last + 30, 100:], 5, axis=1)
    elif case == "tall_mark":
        gray[last + 2:last + 18, 97] = 0
    elif case == "touching":
        gray[first - 2:first, 122:124] = 0
    elif case == "unconfirmed":
        register_entry_classification(entries[4], manual_override=True)
    elif case == "overlap":
        entries.append(Entry("saved", 100, first + 40))
    elif case == "no_inset":
        for row in col.lines:
            if row.first_x == 34:
                row.first_x = 65
    elif case == "no_support":
        col.body_mode.support = 6
    elif case == "wrong_width":
        col.lines[11].anchor_width = 7
    elif case == "no_print":
        gray[first + 40:first + 70, :140] = 255
    im = Image.fromarray(gray)
    out = reconcile_indent_entries(im, layout, entries)
    if case == "triple":
        assert [e.y for e in out[len(entries):]] == [first - 1, first + 39, first + 79]
        assert reconcile_indent_entries(im, layout, out) is out
    else:
        assert out is entries


@pytest.mark.parametrize("case", [
    "two_insets", "mixed_neighbors", "no_right_matches", "shifted", "three_insets",
    "other_position", "nearby_correction", "same_side", "next_unknown",
])
def test_displaced_start_requires_witnesses_on_both_sides(case):
    starts = [34] * 6 + [0] * 16 + [34] * 6
    inset = {"two_insets": 2, "three_insets": 3}.get(case, 0)
    starts[14:14 + inset] = [34] * inset
    gray, layout, entries = _column(starts, set(range(6, 22)) - set(range(13, 14 + inset)), 38)
    col = layout.columns[0]
    col.entry_modes[0].center = 10
    y = 50 + 40 * 13
    for i in (12, 14 + inset):
        a = 50 + 40 * i
        gray[a:a + 30] = np.roll(gray[a:a + 30], 5, axis=1)
    if case == "no_right_matches":
        gray[y + 40:] = np.roll(gray[y + 40:], 5, axis=1)
    elif case == "shifted":
        col.lines[13].first_x = 14
    elif case == "other_position":
        col.lines[13].anchor_x = 40
    elif case == "nearby_correction":
        entries.append(Entry("saved", 100, y - 2))
    elif case == "same_side":
        for e in entries:
            if e.y > y + 40:
                e.manually_selected = True
    elif case == "next_unknown":
        col.lines[14].role = "unknown"
    out = reconcile_indent_entries(Image.fromarray(gray), layout, entries)
    if case in ("two_insets", "mixed_neighbors"):
        assert [e.y for e in out[len(entries):]] == [y - 1]
    else:
        assert out is entries


@pytest.mark.parametrize("high", [False, True])
@pytest.mark.parametrize("case", [
    "dust", "manual", "word", "wide", "attached", "two_dots", "dash",
    "short_wrap", "drift", "repeated", "real_stroke", "missing_text", "middle",
])
def test_small_irregular_speck_inside_extended_continuation(high, case):
    starts = [0] * 12 + [35] * 5 + [0] * 8
    gray, layout, entries = _column(starts, set(range(len(starts))) - {12, 13, 15, 16}, 35)
    col = layout.columns[0]
    row = col.lines[14]
    row.first_x = 4 if high else -9
    row.has_small_prefix = True
    x, y = 100 + row.first_x, 50 + 14 * 40
    t = y - 1 if high else y + 7
    gray[t:t + 2, x:x + 3] = 0
    gray[t, x + 2] = 255
    if case == "manual":
        register_entry_classification(entries[12], manual_override=True)
    elif case == "word":
        entries[12].word = "keep"
    elif case == "wide":
        gray[t:t + 4, x:x + 5] = 0
    elif case == "attached":
        gray[t - 4:t, x] = 0
    elif case == "two_dots":
        gray[t + 5:t + 7, x:x + 2] = 0
    elif case == "dash":
        gray[t, x:x + 9] = 0
    elif case == "short_wrap":
        col.lines[12].role = "entry"
    elif case == "drift":
        col.lines[16].first_x += 10
    elif case == "repeated":
        gray[50:80] = gray[y:y + 30]
        gray[49] = gray[y - 1]
        col.lines[0].first_x = row.first_x
    elif case == "real_stroke":
        gray[y + 7:y + 21, 100:103] = 0
    elif case == "missing_text":
        gray[y:y + 30, 135:] = 255
    elif case == "middle":
        gray[t:t + 2, x:x + 3] = 255
        gray[y + 10:y + 12, x:x + 3] = 0
    result = reconcile_indent_entries(Image.fromarray(gray), layout, entries)
    if case == "dust":
        assert result == entries[:12] + entries[13:]
    else:
        assert result is entries


@pytest.mark.parametrize("case", [
    "chapter", "column_head", "first_entry", "near_body", "asymmetric", "disconnected",
    "too_small", "with_caption", "border", "manual", "confirmed", "other_source",
    "override", "outside", "shallow", "extra_column", "wrong_role", "skewed",
])
def test_chapter_straddling_the_gutter_needs_one_isolated_oversized_component(case):
    gray, layout, markers = _column([0, 33] * 12, range(0, 24, 2), 33)
    left = layout.columns[0]
    right = deepcopy(left)
    layout.columns.append(right)
    right.left, right.right = 680, 1200
    gray = np.pad(gray, ((400, 0), (0, 650)), constant_values=255)
    gray[:, 650:] = gray[:, 70:720].copy()
    layout.body_top = 245
    for col in layout.columns:
        for row in col.lines:
            row.y0 += 185
            row.y1 += 185
    for e in markers:
        e.y += 400
    for e in deepcopy(markers):
        e.x += 580
        markers.append(e)
    row = SimpleNamespace(y0=6, y1=36, first_x=-30, anchor_x=0, anchor_width=25,
                          anchor_height=30, has_small_prefix=False, role="entry")
    right.lines.insert(0, row)
    auto = "page_understanding:ordinary_layout_role"
    top = Entry("", 680, 249, ocr_source=auto)
    markers.insert(0, top)
    # A single display glyph with ink across the gutter and a serif in
    # the right column. Only its lower edge was assigned an entry role.
    gray[175:280, 640:660] = 0
    gray[175:194, 595:705] = 0
    gray[264:280, 590:710] = 0
    if case == "column_head":
        gray[150:300] = np.roll(gray[150:300], 90, axis=1)
    elif case == "first_entry":
        row.first_x = 0
    elif case == "near_body":
        right.lines[1].y0 -= 140
    elif case == "asymmetric":
        left.lines[0].y0 += 80
    elif case == "disconnected":
        gray[200:225] = 255
    elif case == "too_small":
        gray[150:224] = 255
    elif case == "with_caption":
        gray[258:275, 735:811] = 0
    elif case == "border":
        gray[110:410, 649:651] = 0
    elif case == "manual":
        top.manually_selected = True
    elif case == "confirmed":
        top.word = "A"
    elif case == "other_source":
        top.ocr_source = "symbol"
    elif case == "override":
        register_entry_classification(top, manual_override=True)
    elif case == "outside":
        top.y = 300
    elif case == "shallow":
        layout.body_top = 3
    elif case == "extra_column":
        layout.columns.append(deepcopy(left))
    elif case == "wrong_role":
        row.role = "body"
    elif case == "skewed":
        layout.transform.kind = "vertical"
    image = Image.fromarray(gray)
    result = reconcile_indent_entries(image, layout, markers)
    if case == "chapter":
        assert result == markers[1:]
        assert reconcile_indent_entries(image, layout, result) is result
    else:
        assert result is markers


@pytest.mark.parametrize("empty_side", [0, 1])
def test_spanning_initial_ignores_column_without_a_body_model(empty_side):
    gray, layout, markers = _column([0, 34] * 12, range(0, 24, 2), 34)
    layout.columns.insert(empty_side, SimpleNamespace(body_mode=None))
    assert reconcile_indent_entries(Image.fromarray(gray), layout, markers) is markers
