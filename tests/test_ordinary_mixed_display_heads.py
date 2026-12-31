"""Spaced display glyphs on dictionary pages with ordinary circle entries."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.models import AppSettings
from picture_capture.ordinary.large_head_evidence import (
    _isolated_display_glyphs, detect_ordinary_large_head_entries,
)


def _page():
    mask = np.zeros((210, 280), dtype=bool)
    mask[20:40, 20:200] = True
    # Three disconnected strokes and two horizontal bars, followed by
    # pronunciation and a right-aligned reference number.
    for x in (28, 43, 58):
        mask[66:102, x:x + 4] = True
    mask[73:76, 28:62] = True
    mask[94:97, 28:62] = True
    mask[70:99, 72:160:3] = True
    mask[76:95, 230:255] = True
    mask[112:132, 20:200] = True
    return mask


def test_display_glyph_keeps_physical_coordinates_with_a_widened_margin():
    assert _isolated_display_glyphs(_page(), 20, 20) == [(28, 66, 62, 102)]


@pytest.mark.parametrize("reason", ["title", "short_glyph", "joined", "tight", "no_text", "inset"])
def test_display_glyph_rejects_ambiguous_rows(reason):
    mask = _page()
    if reason == "title":
        mask[:42] = False
    elif reason == "short_glyph":
        mask[66:81, :65] = False
    elif reason == "joined":
        mask[66:102, 60:145] = True
    elif reason == "tight":
        mask[52:62, 20:200] = True
    elif reason == "no_text":
        mask[66:102, 70:] = False
    else:
        mask[66:102, :43] = False
    assert _isolated_display_glyphs(mask, 20, 20) == []


def test_marker_profile_proposes_glyph_through_existing_row_guards(monkeypatch):
    from picture_capture.ordinary import large_head_evidence as detector

    # Isolate the fallback when the component pass cannot separate the title.
    monkeypatch.setattr(detector, "_candidate_boxes", lambda *args: [])
    image = Image.fromarray(np.where(_page(), 0, 255).astype("uint8")).convert("RGB")
    line = SimpleNamespace(y0=66, y1=102, first_x=8, anchor_x=8, role="body")
    col = SimpleNamespace(left=20, right=270, index=0, lines=[line])
    layout = SimpleNamespace(columns=[col], body_top=0, body_bottom=210,
                             ordinary_line_height=20, source_size=image.size,
                             transform=LayoutTransform("identity"))
    understanding = SimpleNamespace(layout=layout)
    settings = AppSettings(ocr_language="chi_sim", profile_symbol_inventory_version=1,
                           profile_allow_marker_prefix=True, profile_entry_marker_symbols="○●")
    def detect():
        return detect_ordinary_large_head_entries(image, understanding, settings)

    assert [(e.x, e.y) for e in detect()] == [(20, 66)]
    assert line.role == "body"
    line.first_x = line.anchor_x = 58
    assert not detect()
    line.first_x = line.anchor_x = 8
    settings.profile_allow_marker_prefix = False
    assert not detect()


def _screened_page():
    # Sparse gray dots distributed across the printed column, not just
    # behind the label. Dark print remains connected and aligned to the left.
    gray = np.full((320, 270), 255, dtype=np.uint8)
    for y in (35, 180):
        gray[y:y + 48:4, 24:242:4] = 210
        gray[y + 8:y + 40, 28:96:3] = 10
    column = SimpleNamespace(left=20, right=250)
    layout = SimpleNamespace(
        columns=[column], ordinary_line_height=20, body_top=10, body_bottom=310,
        transform=LayoutTransform("identity"),
    )
    return gray, layout


def test_repeated_screen_requires_full_width_and_dark_label():
    from picture_capture.ordinary.screened_heading import screened_heading_evidence

    gray, layout = _screened_page()

    def detect():
        return [(e.x, e.y) for e in screened_heading_evidence(Image.fromarray(gray), layout)]

    assert detect() == [(20, 43), (20, 188)]
    gray[180:228, 125:] = 255
    assert detect() == []  # partial second screen, isolated first screen
    gray[180:228:4, 24:242:4] = 210
    gray[180:228, 20:105] = 255
    assert detect() == []  # no dark second label


def test_paper_noise_or_solid_band_does_not_authorize_a_heading():
    from picture_capture.ordinary.screened_heading import screened_heading_evidence

    gray, layout = _screened_page()
    gray[gray == 210] = 255
    assert not screened_heading_evidence(Image.fromarray(gray), layout)
    gray[::4, ::4] = 210
    assert not screened_heading_evidence(Image.fromarray(gray), layout)
    gray[35:83, :] = 200
    gray[180:228, :] = 200
    assert not screened_heading_evidence(Image.fromarray(gray), layout)


def test_single_screen_needs_same_column_circles_and_separate_reference_number():
    from picture_capture.models import Entry
    from picture_capture.ordinary.screened_heading import screened_heading_evidence

    gray, layout = _screened_page()
    gray[35:83] = 255
    circles = [Entry(word="", x=20, y=y, ocr_source="ordinary_circle_prefix")
               for y in (20, 48, 76, 104, 132)]

    def detect(entries):
        return [e.y for e in screened_heading_evidence(Image.fromarray(gray), layout, entries)]

    assert not detect(circles)
    gray[196:211, 202:210] = 20
    gray[196:211, 221:229] = 20
    assert detect(circles) == [188]
    assert not detect(circles[:2])
    assert not detect([circles[0]] * 5)
    assert not detect([Entry(word="", x=20, y=e.y, ocr_source="ordinary_symbol_evidence")
                       for e in circles])
    assert not detect([Entry(word="", x=280, y=e.y, ocr_source=e.ocr_source) for e in circles])
    gray[190:215, 95:215:3] = 10
    assert not detect(circles)
