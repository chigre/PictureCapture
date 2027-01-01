"""Independent visual checks for neighboring outer/inner starts."""
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from picture_capture.models import Entry
from picture_capture.ordinary.indent_evidence import reconcile_indent_entries


def _page(*, spill=False, thin=False, overhang=2):
    image = Image.new("L", (460, 420), 255)
    pen = ImageDraw.Draw(image)
    rows, entries = [], []
    for i, (x, role) in enumerate([(0, "entry"), (12 if spill else 0, "entry" if spill else "body"),
                                   (12, "body"), (0, "entry")]):
        y = 80 + 24 * i
        for v in range(90 + x, 260, 10):
            pen.rectangle((v, y, v + (1 if thin else 4), y + 15), fill=0)
        rows.append(SimpleNamespace(y0=y - 40, y1=y - 20, role=role,
                                    first_x=-12 if spill and i < 2 else x,
                                    has_small_prefix=False, anchor_height=13))
        if role == "entry":
            entries.append(Entry("", 90, y - 2, ocr_source="page_understanding:ordinary_layout_role"))
    if spill:
        for v in (104 + overhang - 22, 104 + overhang - 9):
            pen.rectangle((78, v, 85, v + 8), fill=0)
    col = SimpleNamespace(left=90, right=400, lines=rows,
                          entry_modes=[SimpleNamespace(support=9, center=0)],
                          body_mode=SimpleNamespace(support=20, center=12))
    layout = SimpleNamespace(columns=[col], body_top=40, ordinary_line_height=20,
                             indent_type="body", transform=SimpleNamespace(kind="identity"))
    return image, layout, entries


def test_heavy_outer_row_between_confirmed_heads_recovers_in_source_coordinates():
    image, layout, entries = _page()
    result = reconcile_indent_entries(image, layout, entries)
    assert result[:-1] == entries
    new = result[-1]
    assert (new.x, new.y, new.ocr_source) == (90, 103, "ordinary_bold_indent")
    assert reconcile_indent_entries(image, layout, result) == result


@pytest.mark.parametrize("case", ["thin", "punctuation", "single", "inner", "touching", "other"])
def test_missing_role_alone_does_not_authorize_a_new_head(case):
    image, layout, entries = _page(thin=case == "thin")
    col = layout.columns[0]
    if case == "punctuation":
        ImageDraw.Draw(image).rectangle((99, 104, 150, 123), fill=255)
    if case == "single":
        entries.pop()
    if case == "inner":
        col.lines[1].first_x = 12
    if case == "touching":
        ImageDraw.Draw(image).line((96, 101, 96, 108), fill=0)
    if case == "other":
        col.entry_modes.append(SimpleNamespace(support=8, center=-10))
    assert reconcile_indent_entries(image, layout, entries) == entries


def test_stacked_prefix_tail_cannot_create_a_second_entry():
    image, layout, entries = _page(spill=True)
    result = reconcile_indent_entries(image, layout, entries)
    assert result == [entries[0], entries[2]]
    assert result[0] is entries[0]


@pytest.mark.parametrize("case", ["isolated", "manual", "proven", "true_head", "long", "absent"])
def test_keep_independent_heads_and_ambiguous_marks(case):
    image, layout, entries = _page(spill=True, overhang=8 if case == "long" else 2)
    if case == "isolated":
        ImageDraw.Draw(image).rectangle((75, 80, 85, 94), fill=255)
    if case == "manual":
        entries[1].manually_selected = True
    if case == "proven":
        entries[1].ocr_source = "ordinary_bracket_pair"
    if case == "true_head":
        ImageDraw.Draw(image).rectangle((90, 105, 100, 119), fill=0)
    if case == "absent":
        entries.pop(0)
    assert reconcile_indent_entries(image, layout, entries) == entries


def _speck_page():
    image = Image.new("L", (640, 400), 255)
    pen = ImageDraw.Draw(image)
    rows = []
    for i, (x, role) in enumerate([(0, "entry"), (28, "entry"), (28, "body")]):
        y = 80 + i * 48
        for v in range(100 + x, 320, 15):
            pen.rectangle((v, y, v + 9, y + 31), fill=0)
        rows.append(SimpleNamespace(y0=y - 40, y1=y, role=role, anchor_x=x, anchor_height=32,
                                    first_x=4 if i == 1 else x, has_small_prefix=i == 1))
    for x in (104, 107):
        pen.line((x, 156, x + 1, 156), fill=0)
    col = SimpleNamespace(left=100, right=520, lines=rows,
                          entry_modes=[SimpleNamespace(support=10, center=0)],
                          body_mode=SimpleNamespace(support=25, center=28))
    layout = SimpleNamespace(columns=[col], body_top=40, ordinary_line_height=40,
                             indent_type="body", transform=SimpleNamespace(kind="identity"))
    entries = [Entry("", 100, y, ocr_source="page_understanding:ordinary_layout_role")
               for y in (78, 126)]
    return image, layout, entries


def test_separated_dust_in_blank_head_lane_does_not_start_a_new_entry():
    image, layout, entries = _speck_page()
    result = reconcile_indent_entries(image, layout, entries)
    assert result == entries[:1] and result[0] is entries[0]
    assert len(entries) == 2


@pytest.mark.parametrize("case", ["dot", "dash", "prefix", "two_modes", "shift", "weak",
                                  "manual", "word", "unconfirmed", "end", "vertical"])
def test_ambiguous_prefix_or_unproven_indent_never_vetoes_a_head(case):
    image, layout, entries = _speck_page()
    col = layout.columns[0]
    pen = ImageDraw.Draw(image)
    if case == "dot":
        pen.rectangle((107, 155, 110, 157), fill=255)
    if case == "dash":
        pen.line((101, 156, 117, 156), fill=0)
    if case == "prefix":
        pen.rectangle((101, 129, 110, 141), fill=0)
    if case == "two_modes":
        col.entry_modes.append(SimpleNamespace(support=8, center=6))
    if case == "shift":
        col.lines[2].first_x = 11
    if case == "weak":
        col.body_mode.support = 3
    if case == "manual":
        entries[1].manually_selected = True
    if case == "word":
        entries[1].word = "kept"
    if case == "unconfirmed":
        entries.pop(0)
    if case == "end":
        col.lines.pop()
    if case == "vertical":
        layout.transform.kind = "vertical-rl"
    assert reconcile_indent_entries(image, layout, entries) == entries


def _ruled_page():
    image, layout, entries = _speck_page()
    col = layout.columns[0]
    layout.columns.insert(0, SimpleNamespace(body_mode=None))
    pen = ImageDraw.Draw(image)
    pen.rectangle((100, 128, 125, 167), fill=255)
    pen.rectangle((56, 12, 58, 380), fill=0)
    pen.rectangle((62, 153, 63, 155), fill=0)
    col.lines[1].first_x = -38
    col.entry_modes.append(SimpleNamespace(support=7, center=-38))
    return image, layout, entries


def test_weak_bleed_next_to_vertical_rule_is_not_a_second_entry():
    image, layout, entries = _ruled_page()
    assert reconcile_indent_entries(image, layout, entries) == entries[:1]


@pytest.mark.parametrize("case", ["short", "head", "symbol", "manual", "thick", "left", "clean"])
def test_gutter_requires_a_thin_rule_small_debris_and_an_empty_head_lane(case):
    image, layout, entries = _ruled_page()
    pen = ImageDraw.Draw(image)
    if case == "short":
        pen.rectangle((56, 12, 58, 126), fill=255)
    if case == "head":
        pen.rectangle((100, 130, 116, 158), fill=0)
    if case == "symbol":
        pen.rectangle((63, 132, 69, 145), fill=0)
    if case == "manual":
        entries[1].manually_selected = True
    if case == "thick":
        pen.rectangle((50, 12, 60, 380), fill=0)
    if case == "left":
        layout.columns.pop(0)
    if case == "clean":
        pen.rectangle((62, 153, 63, 155), fill=255)
    assert reconcile_indent_entries(image, layout, entries) == entries


def _joined_page():
    image, layout, entries = _page()
    row = layout.columns[0].lines[1]
    row.anchor_height = 19
    row.anchor_width = 34
    row.anchor_x = 0
    pen = ImageDraw.Draw(image)
    pen.rectangle((90, 111, 124, 113), fill=0)
    pen.rectangle((102, 128, 260, 147), fill=255)
    for x in range(102, 260, 9):
        pen.line((x, 128, x, 144), fill=0)
    return image, layout, entries


def test_joined_outer_letters_can_precede_a_light_inner_continuation():
    image, layout, entries = _joined_page()
    result = reconcile_indent_entries(image, layout, entries)
    assert result[:-1] == entries
    assert (result[-1].x, result[-1].y) == (90, 103)
    assert reconcile_indent_entries(image, layout, result) is result


@pytest.mark.parametrize("case", ["narrow", "missing", "inset", "prefix", "weak", "heavy", "tall", "short"])
def test_tall_anchor_requires_independent_bold_neighbours_and_inner_contrast(case):
    image, layout, entries = _joined_page()
    prev, row, follow, _ = layout.columns[0].lines
    pen = ImageDraw.Draw(image)
    if case == "narrow":
        row.anchor_width = 16
    if case == "missing":
        row.anchor_x = None
    if case == "inset":
        row.anchor_x = 10
    if case == "prefix":
        prev.has_small_prefix = True
    if case == "weak":
        pen.rectangle((99, 80, 160, 99), fill=255)
    if case == "heavy":
        pen.rectangle((102, 128, 170, 143), fill=0)
    if case == "short":
        follow.y1 = follow.y0 + 5
    if case == "tall":
        row.anchor_height = 24
    assert reconcile_indent_entries(image, layout, entries) is entries


def _long_definition():
    image, layout, entries = _joined_page()
    col = layout.columns[0]
    first, _, inner, last = col.lines
    first.anchor_width = 32
    inner.anchor_x = 12
    pen = ImageDraw.Draw(image)
    for i in range(1, 8):
        y = 128 + 24 * i
        pen.rectangle((90, y, 260, y + 20), fill=255)
        for x in range(102, 260, 9):
            pen.line((x, y, x, y + 16), fill=0)
        col.lines.insert(-1, SimpleNamespace(**(vars(inner) | {"y0": y - 40, "y1": y - 20})))
    last.y0 += 168
    last.y1 += 168
    entries[-1].y += 168
    for x in range(90, 260, 10):
        pen.rectangle((x, 320, x + 4, 335), fill=0)
    return image, layout, entries


def test_wide_bold_head_can_start_a_long_indented_definition():
    image, layout, entries = _long_definition()
    result = reconcile_indent_entries(image, layout, entries)
    assert result[:-1] == entries
    assert (result[-1].x, result[-1].y) == (90, 103)
    assert reconcile_indent_entries(image, layout, result) is result


@pytest.mark.parametrize("case", ["gap", "off_lane", "prefix", "no_anchor", "other_start",
                                  "narrow", "unknown", "no_end", "marker", "weak_end"])
def test_never_trace_across_an_unconfirmed_body_run(case):
    image, layout, entries = _long_definition()
    lines = layout.columns[0].lines
    middle = lines[5]
    if case == "gap":
        middle.y0 += 9
    if case == "off_lane":
        middle.anchor_x = 2
    if case == "prefix":
        middle.has_small_prefix = True
    if case == "no_anchor":
        middle.anchor_x = None
    if case == "other_start":
        middle.first_x = 1
    if case == "narrow":
        lines[0].anchor_width = 12
    if case == "unknown":
        middle.role = "unknown"
    if case == "no_end":
        lines.pop()
    if case == "marker":
        entries.append(Entry("", 90, middle.y0 + 39, manually_selected=True))
    if case == "weak_end":
        ImageDraw.Draw(image).rectangle((90, 320, 260, 340), fill=255)
    assert reconcile_indent_entries(image, layout, entries) is entries


@pytest.mark.parametrize("case", ["bleed", "symbol", "head", "touching", "wide", "manual"])
def test_scattered_bleed_beyond_the_rule_requires_a_clear_head_lane(case):
    image, layout, entries = _ruled_page()
    pen = ImageDraw.Draw(image)
    pen.rectangle((110, 136, 111, 138), fill=0)
    if case == "symbol":
        pen.rectangle((108, 138, 114, 146), fill=0)
    if case == "head":
        pen.point((102, 142), fill=0)
    if case == "touching":
        pen.line((124, 138, 128, 138), fill=0)
    if case == "wide":
        pen.line((110, 153, 117, 153), fill=0)
    if case == "manual":
        entries[1].manually_selected = True
    expected = entries[:1] if case == "bleed" else entries
    assert reconcile_indent_entries(image, layout, entries) == expected


@pytest.mark.parametrize("space", [0, 1, 2])
def test_inset_debris_must_be_disconnected_from_printed_text(space):
    image, layout, entries = _ruled_page()
    pen = ImageDraw.Draw(image)
    pen.point((110, 137), fill=0)
    pen.rectangle((126 - space, 140, 127 - space, 141), fill=0)
    expected = entries[:1] if space else entries
    assert reconcile_indent_entries(image, layout, entries) == expected
