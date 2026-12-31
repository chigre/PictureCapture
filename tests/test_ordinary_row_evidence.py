"""Marginal rules, pencil strokes and dots are not dictionary entries."""
from types import SimpleNamespace as NS

import pytest
from PIL import Image, ImageDraw

from picture_capture.models import AppSettings, Entry
from picture_capture.ordinary.row_evidence import correct_margin_artifacts


def _page(kind):
    image = Image.new("L", (600, 720), 255)
    draw = ImageDraw.Draw(image)
    lines, entries = [], []
    left, top = 50, 25

    def row(y, x, height=20, role="entry", source="ordinary_bracket_pair"):
        lines.append(NS(y0=y-top, y1=y-top+height, first_x=x, anchor_x=x,
                        anchor_width=10, anchor_height=height, role=role))
        if role == "entry":
            entries.append(Entry("", left, y-2, ocr_source=source))
        draw.rectangle((left+x, y, left+155, y+height-1), fill=20)

    for i in range(15):
        row(30+25*i, 4)
    y = 405
    if kind == "rule":
        row(y, 24, role="body")
        y += 25
    elif kind == "pencil":
        row(y, 4, 38, source="page_understanding:ordinary_layout_role")
        entries[-1].ocr_oversized_cjk = True
        y += 41
    elif kind == "tail":
        y += 160
    if kind == "tail":
        draw.line((left+16, y, left-12, y+41), fill=110, width=5)
        lines.append(NS(y0=y-top, y1=y-top+14, role="entry", anchor_height=14,
                        anchor_width=14, anchor_x=5, first_x=5))
    else:
        row(y, 24, role="body")
        lines[-1].role = "entry"
        if kind == "pencil":
            lines[-1].anchor_x = lines[-1].first_x = 2
            lines[-1].anchor_width = 4
            draw.line((left+9, y, left+2, y+16), fill=155, width=5)
            row(y+26, 24, role="body")
        else:
            lines[-1].first_x = -5
            draw.line((left-5, y-65 if kind == "rule" else y+10, left-5, y+16),
                      fill=15, width=3)
    entries.append(Entry("", left, y, ocr_source="page_understanding:ordinary_layout_role"))
    col = NS(left=left, right=290, lines=lines, body_mode=NS(center=28, support=6),
             entry_modes=[NS(center=8, support=8)])
    layout = NS(columns=[col, NS(left=330)], indent_type="body", body_top=top,
                ordinary_line_height=20, transform=NS(kind="identity"))
    return image, AppSettings(dictionary_profile_id="cjk_visual", ocr_language="chi_sim"), layout, entries


@pytest.mark.parametrize(("kind", "reason"), [
    ("dot", "outside_mark"), ("rule", "outside_mark"),
    ("pencil", "pale_mark"), ("tail", "terminal_stroke"),
])
def test_only_unverified_margin_role_is_removed(kind, reason):
    image, settings, layout, entries = _page(kind)
    kept, events = correct_margin_artifacts(image, settings, layout, entries)
    assert events == [{"column": 0, "y": entries[-1].y, "reason": reason}]
    assert len(kept) == len(entries) - 1
    assert all(a is b for a, b in zip(kept, entries[:-1], strict=True))


@pytest.mark.parametrize("case", [
    "bracket", "large", "single", "selected", "text", "other", "weak", "drift",
    "short_head", "rotated", "head_indent", "few_pairs", "body_shift", "intervening_gap",
])
def test_preserve_verified_or_ambiguous_rows(case):
    image, settings, layout, entries = _page("rule")
    candidate = entries[-1]
    col = layout.columns[0]
    if case == "bracket":
        candidate.ocr_source = "ordinary_bracket_pair"
    elif case == "large":
        candidate.ocr_oversized_cjk = True
    elif case == "single":
        candidate.ocr_single_cjk = True
    elif case == "selected":
        candidate.manually_selected = True
    elif case == "text":
        candidate.word = "a"
    elif case == "other":
        candidate.ocr_source = "ordinary_symbol_evidence"
    elif case == "weak":
        col.body_mode.support = 1
    elif case == "drift":
        col.lines[-3].anchor_x = 20
    elif case == "short_head":
        ImageDraw.Draw(image).line((55, candidate.y, 55, candidate.y+12), fill=140)
    elif case == "rotated":
        layout.transform.kind = "vertical-rl"
    elif case == "head_indent":
        layout.indent_type = "headword"
    elif case == "few_pairs":
        entries = entries[-4:]
    elif case == "body_shift":
        col.lines[-2].anchor_x = 2
    else:
        col.lines[-2].y1 -= 14
    assert correct_margin_artifacts(image, settings, layout, entries) == (entries, [])


@pytest.mark.parametrize("kind", ["pencil", "tail"])
def test_protect_real_ink_next_to_pencil_or_below_whitespace(kind):
    image, settings, layout, entries = _page(kind)
    y = entries[-1].y
    draw = ImageDraw.Draw(image)
    if kind == "pencil":
        draw.line((58, y, 58, y+15), fill=60, width=3)
    else:
        draw.rectangle((82, y, 93, y+12), fill=50)
    assert correct_margin_artifacts(image, settings, layout, entries) == (entries, [])


def _layout_role(x, y):
    return Entry("", x, y, ocr_source="page_understanding:ordinary_layout_role")


def test_isolated_gutter_title_requires_one_connected_shape_across_both_columns():
    image, settings, layout, entries = _page("dot")
    column = layout.columns[0]
    # Move the existing bracket column right, reserving space above it.
    image = Image.new("L", image.size, 255)
    column.left, column.right = 330, 570
    for line in column.lines:
        line.y0 += 140
        line.y1 += 140
    for entry in entries:
        entry.x = 330
        entry.y += 140
    layout.columns = [NS(left=50, right=290, lines=[NS(y0=180)]), column]
    column.lines[:0] = [NS(role="entry", y0=y, y1=y+24, first_x=-6, anchor_x=0)
                        for y in (0, 26)]
    entries[:0] = [_layout_role(330, 25), _layout_role(330, 51)]
    draw = ImageDraw.Draw(image)
    draw.rectangle((285, 25, 335, 75), outline=20, width=5)

    def detect():
        return correct_margin_artifacts(image, settings, layout, entries)

    kept, events = detect()
    assert kept == entries[2:]
    assert [e["reason"] for e in events] == ["gutter_title"] * 2
    draw.rectangle((395, 27, 420, 43), fill=0)  # accompanying word
    assert detect() == (entries, [])
    draw.rectangle((395, 27, 420, 43), fill=255)
    draw.rectangle((285, 48, 335, 50), fill=255)  # two separate glyphs
    assert detect() == (entries, [])


def test_split_first_head_uses_crossing_strokes_and_preserves_source_identity():
    image, settings, layout, entries = _page("dot")
    lines = layout.columns[0].lines
    image = Image.new("L", image.size, 255)
    lines[0].role = "body"
    lines[0].y1 = lines[1].y0
    entries[0:2] = [_layout_role(50, 53)]
    draw = ImageDraw.Draw(image)
    for x in (51, 88):
        draw.rectangle((x, 32, x+5, 71), fill=10)
    draw.rectangle((143, 56, 182, 69), fill=10)

    def detect():
        return correct_margin_artifacts(image, settings, layout, entries)

    kept, events = detect()
    assert events == [{"column": 0, "y": 53, "new_y": 31, "reason": "split_head"}]
    assert (kept[0].x, kept[0].y, entries[0].y) == (50, 31, 53)
    assert kept[0].ocr_source == entries[0].ocr_source
    settings.profile_cjk_allow_single_headword = False
    assert detect() == (entries, [])
    settings.profile_cjk_allow_single_headword = True
    draw.rectangle((145, 35, 180, 45), fill=10)
    assert detect() == (entries, [])  # separate printed upper row
    draw.rectangle((145, 35, 180, 45), fill=255)
    draw.rectangle((50, 50, 95, 54), fill=255)
    assert detect() == (entries, [])


def test_diagonal_pen_trail_requires_matching_body_starts_and_protects_real_ink():
    image, settings, layout, entries = _page("dot")
    lines = layout.columns[0].lines
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 122, 270, 253), fill=255)
    for i in range(4, 9):
        line = lines[i]
        y = line.y0 + layout.body_top
        line.anchor_x = 22
        line.role = "body" if i in (4, 8) else "entry"
        line.first_x = 22 if line.role == "body" else -5
        draw.rectangle((72, y, 207, y+17), fill=20)
    entries[-1].ocr_source = "ordinary_bracket_pair"
    entries[3].ocr_source = "page_understanding:ordinary_layout_role"
    entries[4:9] = [_layout_role(50, y) for y in (155, 180, 205)]

    def detect():
        return correct_margin_artifacts(image, settings, layout, entries)

    assert detect() == (entries, [])
    draw.line((61, 157, 32, 221), fill=90, width=5)
    kept, events = detect()
    assert kept == entries[:4] + entries[7:]
    assert [e["reason"] for e in events] == ["crossed_body"] * 3
    broken = image.copy()
    ImageDraw.Draw(broken).rectangle((30, 179, 65, 192), fill=255)
    assert correct_margin_artifacts(broken, settings, layout, entries) == (entries, [])
    lines[8].anchor_x = 10
    assert detect() == (entries, [])
    lines[8].anchor_x = 22
    draw.rectangle((50, 205, 58, 218), fill=10)
    assert detect() == (entries, [])


def test_single_gutter_fragment_requires_crossing_the_actual_gutter():
    image, settings, layout, entries = _page("dot")
    column = layout.columns[0]
    image = Image.new("L", image.size, 255)
    column.left, column.right = 330, 570
    for line in column.lines:
        line.y0 += 140
        line.y1 += 140
    for entry in entries:
        entry.x = 330
        entry.y += 140
    layout.columns = [NS(left=50, right=290, lines=[NS(y0=180)]), column]
    column.lines.insert(0, NS(role="entry", y0=40, y1=48, first_x=-6, anchor_x=None))
    entries.insert(0, _layout_role(330, 65))
    draw = ImageDraw.Draw(image)
    draw.polygon([(308, 18), (336, 73), (282, 73)], fill=30)
    kept, events = correct_margin_artifacts(image, settings, layout, entries)
    assert kept == entries[1:] and events[0]["reason"] == "gutter_title"
    draw.rectangle((260, 10, 294, 80), fill=255)
    assert correct_margin_artifacts(image, settings, layout, entries) == (entries, [])


def test_tiny_mark_needs_an_immediately_following_proven_head():
    image, settings, layout, entries = _page("dot")
    column = layout.columns[0]
    entries[-1].ocr_source = "ordinary_bracket_pair"
    entries.append(_layout_role(50, 456))
    column.lines.append(NS(role="entry", first_x=0, anchor_x=None, y0=428, y1=435))
    entries.append(Entry("", 50, 462, ocr_source="ordinary_verified_final_large_head"))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 453, 51, 459), fill=0)

    def detect():
        return correct_margin_artifacts(image, settings, layout, entries)

    assert detect() == (entries, [])
    entries[-1].ocr_oversized_cjk = True
    kept, events = detect()
    assert kept == entries[:-2] + entries[-1:] and events[0]["reason"] == "speck"
    draw.rectangle((80, 453, 95, 459), fill=10)
    assert detect() == (entries, [])


def test_second_half_of_a_wide_opening_glyph_requires_continuous_print():
    image, settings, layout, entries = _page("dot")
    image = Image.new("L", image.size, 255)
    lines = layout.columns[0].lines
    lines[0].y1 = lines[1].y0
    lines[0].anchor_width = lines[1].anchor_width = 44
    entries[:2] = [_layout_role(50, 30), _layout_role(50, 55)]
    draw = ImageDraw.Draw(image)
    draw.rectangle((51, 33, 95, 72), outline=0, width=6)
    draw.rectangle((143, 52, 190, 71), fill=0)

    def detect():
        return correct_margin_artifacts(image, settings, layout, entries)

    kept, events = detect()
    assert kept == entries[:1] + entries[2:] and events[0]["reason"] == "split_duplicate"
    draw.rectangle((143, 34, 190, 44), fill=0)
    assert detect() == (entries, [])
    draw.rectangle((143, 34, 190, 44), fill=255)
    draw.rectangle((50, 51, 98, 54), fill=255)
    assert detect() == (entries, [])


def test_two_outside_marks_must_each_have_an_empty_printed_head_lane():
    image, settings, layout, entries = _page("dot")
    column = layout.columns[0]
    column.lines.append(NS(y0=405, y1=425, first_x=-7, role="entry", anchor_x=23,
                           anchor_width=12, anchor_height=20))
    entries.append(_layout_role(50, 430))
    draw = ImageDraw.Draw(image)
    draw.rectangle((73, 430, 224, 449), fill=10)
    kept, events = correct_margin_artifacts(image, settings, layout, entries)
    assert kept == entries[:-2] and [e["reason"] for e in events] == ["outside_mark"] * 2
    draw.rectangle((54, 430, 58, 449), fill=20)
    assert correct_margin_artifacts(image, settings, layout, entries)[0] == entries[:-2] + entries[-1:]
