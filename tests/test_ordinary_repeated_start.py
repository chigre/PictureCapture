"""Conservative local print comparison for detached, narrow initials."""
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from picture_capture.models import Entry
from picture_capture.ordinary.indent_evidence import reconcile_indent_entries


def _sample():
    img = Image.new("L", (520, 400), 255)
    lines, entries = [], []
    for i, role in enumerate(("entry", "entry", "body", "body", "body", "entry")):
        y = 60 + 48 * i
        inset = 40 if i in (2, 4) else 0
        lines.append(SimpleNamespace(y0=y - 20, y1=y + 20, role=role, first_x=inset,
                                     anchor_x=inset, anchor_width=22, anchor_height=24,
                                     has_small_prefix=False))
        if role == "entry":
            entries.append(Entry("", 50, y - 1, ocr_source="page_understanding:ordinary_layout_role"))
        for x in range(50 + inset, 210, 14):
            ImageDraw.Draw(img).rectangle((x, y + 4, x + 9, y + 35), fill=0)
            ImageDraw.Draw(img).rectangle((x + 3, y + 10, x + 6, y + 25), fill=255)
    col = SimpleNamespace(left=50, right=470, lines=lines,
                          entry_modes=[SimpleNamespace(support=9, center=0)],
                          body_mode=SimpleNamespace(support=25, center=40))
    layout = SimpleNamespace(columns=[col], body_top=20, ordinary_line_height=40,
                             indent_type="body", transform=SimpleNamespace(kind="identity"))
    return img, layout, entries


@pytest.mark.parametrize("prefix", [False, True])
def test_confirmed_starts_can_span_an_inset_continuation(prefix):
    img, layout, entries = _sample()
    layout.columns[0].lines[1].has_small_prefix = prefix
    result = reconcile_indent_entries(img, layout, entries)
    assert result[:-1] == entries and len(entries) == 3
    assert (result[-1].x, result[-1].y, result[-1].ocr_source) == (50, 207, "ordinary_bold_indent")
    assert reconcile_indent_entries(img, layout, result) is result


@pytest.mark.parametrize("case", [
    "no_previous", "no_next", "missing", "other_column", "prefix", "marker", "shift",
    "thin_end", "changed_neighbour", "touching", "gap", "dirt", "different_mode",
    "no_anchor", "weak", "extra_indent", "wide", "clipped", "intervening", "rotated",
])
def test_repetition_is_not_sufficient_without_independent_geometry_and_ink(case):
    img, layout, entries = _sample()
    col = layout.columns[0]
    row = col.lines[3]
    pen = ImageDraw.Draw(img)
    if case == "no_previous":
        col.lines[2].role = "unknown"
    if case == "no_next":
        col.lines[-1].role = "unknown"
    if case == "missing":
        entries.pop(0)
    if case == "other_column":
        entries[0].x = 340
    if case == "prefix":
        row.has_small_prefix = True
    if case == "marker":
        entries.append(Entry("", 50, 218, manually_selected=True))
    if case == "shift":
        row.first_x = 10
    if case == "thin_end":
        pen.rectangle((130, 204, 170, 243), fill=255)
    if case == "changed_neighbour":
        pen.rectangle((50, 60, 109, 99), fill=255)
        for x in range(57, 110, 14):
            pen.rectangle((x, 64, x + 7, 95), fill=0)
    if case == "touching":
        pen.line((89, 201, 89, 210), fill=0)
    if case == "gap":
        col.lines[-1].y0 += 16
    if case == "dirt":
        pen.point((57, 205), fill=0)
    if case == "different_mode":
        col.entry_modes.append(SimpleNamespace(support=7, center=5))
    if case == "no_anchor":
        row.anchor_x = None
    if case == "weak":
        col.entry_modes[0].support = 4
    if case == "extra_indent":
        col.lines[2].first_x = 62
    if case == "wide":
        row.anchor_width = 42
    if case == "clipped":
        img = img.crop((0, 0, 150, 400))
    if case == "intervening":
        col.lines[4].role = "unknown"
    if case == "rotated":
        layout.transform.kind = "vertical-rl"
    assert reconcile_indent_entries(img, layout, entries) is entries
