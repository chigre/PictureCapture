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


def test_grouped_body_rows_cannot_supply_one_oversized_head(monkeypatch):
    from picture_capture.ordinary import large_head_evidence as detector

    # Fragment grouping incorrectly joined two ordinary words at the front.
    # The interline whitespace continues through the entire column.
    mask = np.zeros((180, 260), dtype=bool)
    for y in (42, 65):
        mask[y:y + 15, 20:58] = True
        mask[y:y + 15, 68:222:2] = True
    box = (0, 42, 38, 80)

    def grouped(ink, reference, observations):
        if observations is not None:
            observations.append({"box": box, "reason": "geometry_pass"})
        return [box]

    monkeypatch.setattr(detector, "_candidate_boxes", grouped)
    monkeypatch.setattr("picture_capture.layout.column_drift._analysis_left_for_column",
                        lambda *args: 20)
    lines = [SimpleNamespace(y0=y, y1=y + 15, first_x=0, anchor_x=0, role="body")
             for y in (42, 65)]
    col = SimpleNamespace(left=20, right=245, index=0, lines=lines)
    layout = SimpleNamespace(columns=[col], body_top=0, body_bottom=180,
                             ordinary_line_height=20, source_size=(260, 180),
                             transform=LayoutTransform("identity"))
    settings = AppSettings(ocr_language="chi_sim", profile_symbol_inventory_version=1,
                           profile_allow_marker_prefix=True, profile_entry_marker_symbols="○●")

    def detect():
        image = Image.fromarray(np.where(mask, 0, 255).astype("uint8")).convert("RGB")
        diagnostics = []
        result = detect_ordinary_large_head_entries(
            image, SimpleNamespace(layout=layout), settings, diagnostics=diagnostics,
        )
        return result, diagnostics

    result, records = detect()
    assert result == []
    assert records[0]["status"] == "separate_body_rows" and not records[0]["detector_output"]
    settings.profile_allow_marker_prefix = False
    assert len(detect()[0]) == 1
    settings.profile_allow_marker_prefix = True
    mask[57:65, 71:76] = True  # Gap inside a glyph, no corresponding column break.
    assert len(detect()[0]) == 1
    mask[57:65, 71:76] = False
    mask[65:80, 65:] = False  # No second line of independent text.
    assert len(detect()[0]) == 1
    mask[65:80, 68:222:2] = True
    mask[57:65, 41:44] = True  # Real tall first glyph crosses both lines.
    assert len(detect()[0]) == 1


def test_grouped_words_allow_integer_rounding_but_still_require_a_column_gap():
    from picture_capture.ordinary.large_head_evidence import _spans_two_body_rows

    ink = np.zeros((36, 180), dtype=bool)
    ink[:11, :33] = ink[18:, :33] = True
    ink[:15, 45:170:2] = ink[18:, 45:170:2] = True
    assert _spans_two_body_rows(ink, (0, 0, 33, 36), 16)
    ink[17, :33] = True  # genuinely taller lower part
    assert not _spans_two_body_rows(ink, (0, 0, 33, 36), 16)
    ink[17, :33] = False
    ink[14:19, 100] = True
    assert not _spans_two_body_rows(ink, (0, 0, 33, 36), 16)


def test_faded_label_requires_repeated_strong_screens_and_a_number_in_its_column():
    from picture_capture.ordinary.screened_heading import screened_heading_evidence

    gray, layout = _screened_page()
    gray[51:68, 202:228] = 10
    gray[107:155] = gray[35:83]
    # Five dots per leading tile beneath the dark label. Remaining tiles
    # contain the regular screen. The digit block stays separate.
    gray[107:155, 20:78] = 255
    gray[115:147, 28:96:3] = 10
    gray[115:147, 29:96:3] = 10
    gray[108:113:2, [24, 54]] = 210
    gray[150:154:2, [24, 54]] = 210

    def detect():
        return [e.y for e in screened_heading_evidence(Image.fromarray(gray), layout)]

    assert detect() == [43, 115, 188]
    gray[123:140, 202:228] = 255
    assert detect() == [43, 188]
    gray[123:140, 202:228] = 10
    gray[51:68, 202:228] = 255  # no corroborating numbered heading
    assert detect() == [43, 188]
    gray[51:68, 202:228] = 10
    gray[180:228] = 255  # faded screen cannot supply the second strong example
    assert detect() == []


def test_grouped_short_reading_and_definition_require_two_independent_text_spans():
    from picture_capture.ordinary.large_head_evidence import _spans_two_body_rows

    ink = np.zeros((38, 170), dtype=bool)
    ink[:19, :26] = ink[26:, :26] = True
    ink[:19, 42:102] = ink[26:, 36:120] = True
    ink[:, 52:68] = False
    assert _spans_two_body_rows(ink, (0, 0, 26, 38), 17)
    ink[:19, 95:] = False  # too little independent print
    assert not _spans_two_body_rows(ink, (0, 0, 26, 38), 17)
    ink[:19, 88:] = False
    ink[:19, 42:88] = True  # dense but too short
    assert not _spans_two_body_rows(ink, (0, 0, 26, 38), 17)


def test_broken_strips_need_a_complete_page_pattern_and_local_circle_lane():
    from picture_capture.models import Entry
    from picture_capture.ordinary.screened_heading import screened_heading_evidence

    gray, layout = _screened_page()
    gray = np.hstack([gray, gray.copy()])
    layout.columns.append(SimpleNamespace(left=290, right=520))
    # Remove most of the center screen in the second column only.
    gray[:, 378:445] = 255
    markers = [Entry(word="", x=290, y=y, ocr_source="ordinary_circle_prefix")
               for y in (15, 93, 125, 155, 268)]

    def detect():
        return sorted((e.x, e.y) for e in screened_heading_evidence(Image.fromarray(gray), layout, markers))

    assert detect() == [(20, 43), (20, 188), (290, 43), (290, 188)]
    markers[0].x = 20
    assert detect() == [(20, 43), (20, 188)]
    markers[0].x = 290
    gray[180:228, 445:] = 255
    assert detect() == [(20, 43), (20, 188), (290, 43)]
    gray[180:228, :270] = 255
    assert not detect()


def test_two_long_rows_can_share_a_narrow_but_real_break():
    from picture_capture.ordinary.large_head_evidence import _spans_two_body_rows

    ink = np.zeros((35, 240), dtype=bool)
    ink[:14, :32] = ink[22:, :32] = True
    ink[:15, 55:225] = ink[17:, 55:225] = True
    assert _spans_two_body_rows(ink, (0, 0, 32, 35), 17)
    ink[15, 100] = True
    assert not _spans_two_body_rows(ink, (0, 0, 32, 35), 17)
    ink[15, 100] = False
    ink[:, 150:] = False
    assert not _spans_two_body_rows(ink, (0, 0, 32, 35), 17)


def test_short_continuation_needs_two_sided_support_on_both_rows():
    from picture_capture.ordinary.large_head_evidence import _spans_two_body_rows

    ink = np.zeros((30, 240), dtype=bool)
    ink[:13, :230] = ink[18:, :75] = True
    box = (20, 0, 55, 30)
    assert _spans_two_body_rows(ink, box, 17)
    ink[18:, :20] = False
    assert not _spans_two_body_rows(ink, box, 17)
    ink[18:, :20] = True
    ink[:13, 150:] = False
    assert not _spans_two_body_rows(ink, box, 17)


@pytest.mark.parametrize("case", ["erased", "clipped", "one_end", "no_peers", "no_lane"])
def test_partial_halftone_needs_two_strong_screens_and_marker_support(case):
    from picture_capture.models import Entry
    from picture_capture.ordinary.screened_heading import screened_heading_evidence

    gray, layout = _screened_page()
    gray = np.hstack([gray, np.full_like(gray, 255)])
    layout.columns.append(SimpleNamespace(left=290, right=520))
    markers = [Entry("", 290, y, ocr_source="ordinary_circle_prefix")
               for y in (93, 125, 155, 218, 268)]
    if case == "clipped":
        gray[10:52:4, 350:520:4] = 210
        gray[12:46, 296:347:3] = 10
        gray[49, 299:350:29] = 210
    else:
        gray[35:83:4, 294:376:4] = 210
        gray[43:75, 298:350:3] = 10
        if case != "one_end":
            gray[35:83:8, 436:520:9] = 210
            gray[35:83:8, 470:490:9] = 210
    if case == "no_peers":
        gray[:, :270] = 255
    if case == "no_lane":
        markers.pop()
    found = screened_heading_evidence(Image.fromarray(gray), layout, markers)
    expected = {"clipped": [12], "erased": [43]}.get(case, [])
    assert [e.y for e in found if e.x == 290] == expected
