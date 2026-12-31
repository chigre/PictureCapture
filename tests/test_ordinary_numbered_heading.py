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
