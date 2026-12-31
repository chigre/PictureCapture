"""Thumb indexes can shift several consecutive first_x values into the margin."""
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest

from picture_capture.models import Entry
from picture_capture.ordinary.chapter_margin import suppress_chapter_margin


def _page(zoom=1, *, striped=True, prefix=False, head=-4):
    image = Image.new("L", (500, 520), 255)
    pen = ImageDraw.Draw(image)
    for y in range(20, 90, 4 if striped else 1):
        pen.line((22, y, 78, y), fill=0, width=1)
    if prefix:
        pen.rectangle((89, 44, 91, 54), fill=0)
    lines, entries = [], []
    for i, is_head in enumerate([False, True, False] + [False, True, False] * 4):
        dx = head if is_head else head + 14
        top = 20 + i * 24
        for x in range(100 + dx, 178, 14):
            pen.rectangle((x, top, x + 8, top + 15), fill=0)
        entry = i < 3 or is_head
        lines.append(SimpleNamespace(first_x=zoom * (-35 if i < 3 else dx),
                                     y0=zoom * (top - 20), y1=zoom * (top - 4),
                                     role="entry" if entry else "body"))
        if entry:
            entries.append(Entry("", 100 * zoom, zoom * (top - 2),
                                 ocr_source="page_understanding:ordinary_layout_role"))
    column = SimpleNamespace(left=100 * zoom, right=300 * zoom, lines=lines)
    layout = SimpleNamespace(columns=[column], body_top=20 * zoom, body_bottom=510 * zoom,
                             ordinary_line_height=20 * zoom, indent_type="body",
                             transform=SimpleNamespace(kind="identity"))
    return image.resize((500 * zoom, 520 * zoom), Image.Resampling.NEAREST), layout, entries


@pytest.mark.parametrize("zoom, prefix, head", [(1, False, -4), (2, True, -4), (3, False, 3)])
def test_real_starts_distinguish_continuations_from_heads_beside_index(zoom, prefix, head):
    image, layout, entries = _page(zoom, prefix=prefix, head=head)
    entries.append(Entry("", 350 * zoom, entries[0].y, ocr_source=entries[0].ocr_source))
    result, events = suppress_chapter_margin(image, layout, entries)
    assert result == [entries[1], *entries[3:]]
    assert result[0] is entries[1]
    assert events == [{"column": 0, "y": y * zoom, "reason": "striped_chapter_margin"}
                      for y in (18, 66)]


@pytest.mark.parametrize("case", ["solid", "bridge", "weak", "mixed", "short", "rotate", "head"])
def test_index_requires_isolation_repeated_lanes_and_horizontal_body_indent(case):
    image, layout, entries = _page(striped=case != "solid")
    rows = layout.columns[0].lines
    if case == "bridge":
        ImageDraw.Draw(image).line((70, 20, 100, 20), fill=0)
    if case == "weak":
        del rows[8:]
    if case == "mixed":
        for i, row in enumerate(rows[3:]):
            row.first_x += 15 * (i % 2)
    if case == "short":
        rows[1].first_x = 0
    if case == "rotate":
        layout.transform.kind = "vertical-rl"
    if case == "head":
        layout.indent_type = "head"
    assert suppress_chapter_margin(image, layout, entries) == (entries, [])


def test_user_rows_provenance_and_ambiguous_ink_are_protected():
    image, layout, entries = _page()
    entries[0].manually_selected = True
    entries[2].ocr_source = "ordinary_bracket_pair"
    assert suppress_chapter_margin(image, layout, entries) == (entries, [])
    entries[0].manually_selected = False
    entries[2].ocr_source = entries[0].ocr_source
    ImageDraw.Draw(image).line((96, 22, 96, 32), fill=0)
    entries[2].word = "checked"
    assert suppress_chapter_margin(image, layout, entries) == (entries, [])
