"""Positive and counterexamples for unmarked, body-indented headword runs."""
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from picture_capture.models import Entry
from picture_capture.ordinary.indent_evidence import reconcile_indent_entries


def _fixture(run=False, follow="entry"):
    image = Image.new("L", (640, 400), 255)
    pen = ImageDraw.Draw(image)
    rows, entries = [], []
    roles = ("entry", "entry", "body", "entry", "entry") if run else ("body", "entry", follow)
    for i, role in enumerate(roles):
        y = 80 + 48 * i
        x = 0 if run or (i == 2 and role == "entry") else 28
        for v in range(100 + x, 330, 15):
            pen.rectangle((v, y, v + 9, y + 31), fill=0)
        rows.append(SimpleNamespace(y0=y - 40, y1=y, role=role, anchor_x=x, anchor_height=32,
                                    first_x=x if run or i != 1 else 0, has_small_prefix=False))
        if role == "entry":
            entries.append(Entry("", 100, y - 2, ocr_source="page_understanding:ordinary_layout_role"))
    col = SimpleNamespace(left=100, right=520, lines=rows,
                          entry_modes=[SimpleNamespace(support=10, center=0)],
                          body_mode=SimpleNamespace(support=25, center=28))
    layout = SimpleNamespace(columns=[col], body_top=40, ordinary_line_height=40,
                             indent_type="body", transform=SimpleNamespace(kind="identity"))
    return image, layout, entries


def test_isolated_bold_start_in_confirmed_run_is_recovered_only_once():
    image, layout, entries = _fixture(run=True)
    result = reconcile_indent_entries(image, layout, entries)
    assert result[:-1] == entries and len(entries) == 4
    added = result[-1]
    assert (added.x, added.y, added.ocr_source) == (100, 175, "ordinary_bold_indent")
    assert reconcile_indent_entries(image, layout, result) is result


@pytest.mark.parametrize("case", ["inner", "prefix", "nearby", "thin", "thin_neighbour", "gap",
                                  "other_column", "touching", "unknown", "two_modes", "rotated"])
def test_bold_run_needs_consistent_print_and_four_confirmations(case):
    image, layout, entries = _fixture(run=True)
    pen = ImageDraw.Draw(image)
    col = layout.columns[0]
    row = col.lines[2]
    if case == "inner":
        row.first_x = 28
    if case == "prefix":
        row.has_small_prefix = True
    if case == "nearby":
        entries.append(Entry("", 100, 162, manually_selected=True))
    if case.startswith("thin"):
        y = 176 if case == "thin" else 128
        pen.rectangle((100, y, 220, y + 31), fill=255)
        for x in range(100, 220, 10):
            pen.line((x, y, x, y + 31), fill=0)
    if case == "gap":
        col.lines[0].y0 -= 20
        col.lines[0].y1 -= 20
    if case == "other_column":
        entries[0].x = 280
    if case == "touching":
        pen.line((111, 169, 111, 181), fill=0)
    if case == "unknown":
        col.lines[-1].role = "unknown"
    if case == "two_modes":
        col.entry_modes.append(SimpleNamespace(support=9, center=5))
    if case == "rotated":
        layout.transform.kind = "vertical-rl"
    assert reconcile_indent_entries(image, layout, entries) is entries


def _dirt(kind="split", follow="entry"):
    image, layout, entries = _fixture(follow=follow)
    pen = ImageDraw.Draw(image)
    if kind == "split":
        pen.line((100, 140, 103, 140), fill=0)
        pen.point((101, 158), fill=0)
    else:
        row = layout.columns[0].lines[1]
        row.first_x = 14
        row.has_small_prefix = True
        pen.line((114, 159, 118, 153), fill=0, width=2)
    return image, layout, entries


@pytest.mark.parametrize("kind", ["split", "inset"])
@pytest.mark.parametrize("follow", ["entry", "body"])
def test_sparse_marks_on_a_continuation_are_not_an_entry(kind, follow):
    image, layout, entries = _dirt(kind, follow)
    result = reconcile_indent_entries(image, layout, entries)
    assert result == entries[1:]
    assert reconcile_indent_entries(image, layout, result) is result


@pytest.mark.parametrize("case", ["dot", "dash", "compact", "upper", "letter", "body_missing",
                                  "manual", "word", "source", "cjk", "no_anchor", "ambiguous",
                                  "unconfirmed", "preceding", "weak", "crop", "unknown"])
def test_ambiguous_or_protected_continuation_is_left_alone(case):
    image, layout, entries = _dirt("inset" if case in ("compact", "upper") else "split")
    col = layout.columns[0]
    pen = ImageDraw.Draw(image)
    if case == "dot":
        pen.point((101, 158), fill=255)
    if case == "dash":
        pen.line((100, 140, 118, 140), fill=0)
    if case == "compact":
        pen.rectangle((113, 153, 118, 159), fill=0)
    if case == "upper":
        pen.point((114, 135), fill=0)
    if case == "letter":
        pen.rectangle((105, 133, 118, 158), fill=0)
    if case == "body_missing":
        pen.rectangle((128, 128, 240, 167), fill=255)
    if case == "manual":
        entries[0].manually_selected = True
    if case == "word":
        entries[0].word = "kept"
    if case == "source":
        entries[0].ocr_source = "ordinary_bracket_pair"
    if case == "cjk":
        entries[0].ocr_single_cjk = True
    if case == "no_anchor":
        col.lines[1].anchor_x = None
    if case == "ambiguous":
        col.entry_modes.append(SimpleNamespace(support=10, center=5))
    if case == "unconfirmed":
        entries.pop()
    if case == "preceding":
        entries.append(Entry("", 100, 78, manually_selected=True))
    if case == "weak":
        col.entry_modes[0].support = 4
    if case == "crop":
        image = image.crop((0, 0, 208, 400))
    if case == "unknown":
        col.lines[-1].role = "unknown"
    assert reconcile_indent_entries(image, layout, entries) is entries
