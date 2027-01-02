"""Reference blocks support a display row only in a corroborated marker column."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.models import Entry
from picture_capture.ordinary.numbered_heading import numbered_heading_rows
from picture_capture.ordinary.screened_heading import screened_heading_evidence


def _column():
    gray = np.full((400, 300), 255, dtype=np.uint8)
    for y in (48, 168, 288):
        gray[y - 45:y - 25, :270:2] = 0
        gray[y:y + 34, 10:46:3] = 0
        gray[y + 5:y + 30, 53:108:2] = 0
        gray[y + 12:y + 28, 251:265] = 0
        gray[y + 12:y + 28, 273:289] = 0
        gray[y + 45:y + 63, :270:2] = 0
    return gray


def test_repeated_numbered_rows_preserve_body_origin_and_split_strokes():
    gray = np.pad(_column(), ((18, 20), (31, 24)), constant_values=255)
    gray[70:72, :110] = 255  # thin break within the first display glyph
    layout = SimpleNamespace(
        columns=[SimpleNamespace(left=31, right=331)], body_top=18, body_bottom=418,
        ordinary_line_height=20, transform=SimpleNamespace(kind="identity"),
    )
    markers = [Entry(word="", x=31, y=y, ocr_source="ordinary_circle_prefix")
               for y in (22, 113, 142, 233, 260)]

    def detect(entries):
        return [(e.x, e.y, e.ocr_source) for e in
                screened_heading_evidence(Image.fromarray(gray), layout, entries)]

    assert detect(markers) == [(31, y, "ordinary_numbered_heading") for y in (66, 186, 306)]
    assert not detect(markers[:4])
    markers[0].x = 351
    assert not detect(markers)
    markers[0].x, markers[0].y = 31, 65
    assert len(detect(markers)) == 2
    layout.transform.kind = "vertical"
    assert not detect(markers)


@pytest.mark.parametrize("reason", [
    "small", "inset", "tight", "connected", "no_reference", "solid", "rule", "title", "no_text",
])
def test_two_good_labels_and_one_ambiguous_row_do_not_authorize_a_lane(reason):
    gray = _column()
    if reason == "small":
        gray[48:64] = 255
    elif reason == "inset":
        gray[48:82, :22] = 255
    elif reason == "tight":
        gray[36:41, :150] = 0
    elif reason == "connected":
        gray[57:70, 107:251:3] = 0
    elif reason == "no_reference":
        gray[48:82, 220:] = 255
    elif reason == "solid":
        gray[60:76, 251:289] = 0
    elif reason == "rule":
        gray[48:82, 285:289] = 0
    elif reason == "title":
        gray[:48] = 255
    else:
        gray[48:82, 48:120] = 255
    assert not numbered_heading_rows(gray, 20, 0)


def test_smeared_gutter_needs_screen_support_and_two_intact_ends():
    gray = _column()
    gray[60:64, 111:236] = 0
    assert not numbered_heading_rows(gray, 20, 0)
    assert not numbered_heading_rows(gray, 20, 2)
    assert numbered_heading_rows(gray, 20, 3) == [48, 168, 288]
    gray[48:82, 248:] = 255
    assert numbered_heading_rows(gray, 20, 3) == [168, 288]


@pytest.mark.parametrize("case", [
    "three", "no_markers", "width", "blank", "broken", "nearby", "wrong_column",
])
def test_one_clear_reference_per_column_requires_matching_layout_and_local_markers(case):
    strips = [_column() for _ in range(3)]
    for strip in strips:
        strip[105:] = 255
    if case == "blank":
        strips[2][60:76, 240:] = 255
    if case == "broken":
        strips[2][60:64, 111:236] = 0
    layout = SimpleNamespace(
        columns=[SimpleNamespace(left=x, right=x + 300) for x in (0, 300, 600)],
        body_top=0, body_bottom=400, ordinary_line_height=20,
        transform=SimpleNamespace(kind="identity"),
    )
    if case == "width":
        layout.columns[2].right -= 12
    markers = [Entry("", x, y, ocr_source="ordinary_circle_prefix")
               for x in (0, 300, 600) for y in (8, 126, 164, 232, 330)]
    if case == "no_markers":
        markers.pop()
    if case == "wrong_column":
        markers[-1].x = 300
    if case == "nearby":
        markers[-1].y = 46
    found = screened_heading_evidence(Image.fromarray(np.hstack(strips)), layout, markers)
    expected = [0, 300, 600] if case == "three" else [0, 300] if case == "nearby" else []
    assert [(e.x, e.y) for e in found] == [(x, 48) for x in expected]


def test_two_numbered_labels_require_an_independently_screened_match():
    gray = _column()
    gray[265:] = 255
    gray[3:23, :270] = gray[93:111, :270] = 0
    layout = SimpleNamespace(
        columns=[SimpleNamespace(left=0, right=300)], body_top=0, body_bottom=400,
        ordinary_line_height=20, transform=SimpleNamespace(kind="identity"),
    )
    markers = [Entry("", 0, y, ocr_source="ordinary_circle_prefix")
               for y in (8, 126, 234, 288, 330)]
    assert not screened_heading_evidence(Image.fromarray(gray), layout, markers)
    strip = gray[44:87:4, ::4]
    strip[strip == 255] = 198
    found = screened_heading_evidence(Image.fromarray(gray), layout, markers)
    assert [(e.y, e.ocr_source) for e in found] == [
        (48, "ordinary_screened_heading"), (168, "ordinary_numbered_heading"),
    ]


@pytest.mark.parametrize("case", ["inset", "weak", "too_far", "few", "unproven"])
def test_one_pixel_outer_inset_needs_four_strong_groups_and_existing_support(case):
    gray = np.vstack((_column(), _column()[:120]))
    gray[460:476, 240:] = 255
    for x in (240, 252, 268, 279):
        gray[460:476, x:x + 5] = 0
    if case == "weak":
        gray[463:476, 240:245] = 255
    if case == "too_far":
        gray[460:476, 283] = 255
    if case == "few":
        gray[460:476, 245:252] = 0
    if case == "unproven":
        gray[60:76, 240:] = 255
    matches = numbered_heading_rows(gray, 20, 0)
    assert (448 in matches) == (case == "inset")
    if case == "unproven":
        assert not matches


@pytest.mark.parametrize("case", ["stain", "weak", "solid", "missing", "no_screen", "two", "number_above"])
def test_stained_label_needs_three_dark_groups_in_an_independent_screen_lane(case):
    gray = _column()
    gray[145:] = 255
    gray[170:190, :200] = 0  # a following line
    gray[48:82:2, ::2] = 191
    gray[48:82, 108:240:3] = 112  # a broad smear in the original gutter
    gray[48:82, 240:] = 255
    gray[48:82:2, 240::2] = 191
    for x in (241, 260, 282):
        gray[60:76, x:x + 9] = 15
    if case == "weak":
        gray[60:76, 240:] = 120
    elif case == "solid":
        gray[60:76, 241:291] = 10
    elif case == "missing":
        gray[48:82, 100:234] = 255
    elif case == "two":
        gray[60:76, 260:269] = 255
    elif case == "number_above":
        gray[49:54, 250:275] = 0
    assert numbered_heading_rows(gray, 20, 0 if case == "no_screen" else 1) == (
        [48] if case == "stain" else []
    )


@pytest.mark.parametrize("case", ["stroke", "two_rows", "distant", "tight", "no_number"])
def test_detached_last_scanline_still_requires_outer_numbers_and_clear_space(case):
    gray = _column()
    gray[73:83, :112] = 255
    gray[77, 11:32] = 0
    if case == "two_rows":
        gray[78, 11:32] = 0
    elif case == "distant":
        gray[77:79] = gray[77:79][::-1].copy()
    elif case == "tight":
        gray[81:84, :140] = 0
    elif case == "no_number":
        gray[48:82, 240:] = 255
    assert numbered_heading_rows(gray, 20, 0) == ([48, 168, 288] if case == "stroke" else [])
