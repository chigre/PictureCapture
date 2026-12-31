"""Independent visual checks for neighboring outer/inner starts."""
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest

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
