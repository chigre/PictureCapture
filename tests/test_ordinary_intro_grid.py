"""A pair of aligned tables and a spanning caption precede the text columns."""
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest

from picture_capture.models import Entry
from picture_capture.ordinary.intro_grid import suppress_intro_grid


def _page(*, shift=0, dividers=True, connected=True, gap=True):
    image = Image.new("L", (660, 900), 255)
    pen = ImageDraw.Draw(image)
    entries = []
    cols = []
    for left, dy in ((10, 0), (350, shift)):
        cols.append(SimpleNamespace(left=left, right=left + 300))
        for y in (70, 105, 175, 224):
            pen.rectangle((left, y + dy, left + 293, y + dy + 2), fill=0)
        if dividers:
            for x in range(left + 40, left + 290, 55):
                pen.rectangle((x, 105 + dy, x + 2, 224 + dy), fill=0)
        for y in (72, 106, 146, 180, 210, 245, 270, 320, 350, 390):
            entries.append(Entry("", left, y, ocr_source="page_understanding:ordinary_layout_role"))
    for y in (245, 270, 320, 350, 390):
        pen.rectangle((25, y, 615, y + 15), fill=0)
        if not connected or y >= 320:
            pen.rectangle((310, y, 350, y + 15), fill=255)
    if not gap:
        pen.rectangle((120, 286, 165, 899), fill=0)
    layout = SimpleNamespace(columns=cols, body_top=80, body_bottom=860,
                             ordinary_line_height=20, transform=SimpleNamespace(kind="identity"))
    return image, layout, entries


def test_veto_is_bounded_to_intro_and_preserves_provenance_and_manual_rows():
    image, layout, entries = _page()
    entries[0].manually_selected = True
    entries[1].word = "checked"
    entries[2].ocr_source = "ordinary_bracket_pair"
    entries[3].ocr_oversized_cjk = True
    entries[4].ocr_single_cjk = True
    result, events = suppress_intro_grid(image, layout, entries)
    assert result == entries[:5] + entries[7:10] + entries[-3:]
    assert all(a is b for a, b in zip(result[:5], entries[:5]))
    assert len(events) == 9
    assert {e["column"] for e in events} == {0, 1}
    assert all(e["reason"] == "intro_grid" and e["y"] < 300 for e in events)


@pytest.mark.parametrize("kwargs", [
    {"shift": 8}, {"dividers": False}, {"connected": False}, {"gap": False},
])
def test_unproven_grid_or_independent_columns_never_hide_entries(kwargs):
    image, layout, entries = _page(**kwargs)
    assert suppress_intro_grid(image, layout, entries) == (entries, [])


def test_grid_must_be_at_body_start_have_two_columns_and_use_source_axes():
    image, layout, entries = _page()
    layout.body_top = 22
    assert suppress_intro_grid(image, layout, entries) == (entries, [])
    layout.body_top = 80
    layout.transform.kind = "vertical"
    assert suppress_intro_grid(image, layout, entries) == (entries, [])
    layout.transform.kind = "identity"
    layout.columns.pop()
    assert suppress_intro_grid(image, layout, entries) == (entries, [])
