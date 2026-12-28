from types import SimpleNamespace

from picture_capture.detection.dictionary_markers import (
    detect_dictionary_section_heading,
    detect_dictionary_stroke_headings,
)


class Geometry:
    column_starts = [50, 1354, 2658]
    column_widths = [1200, 1200, 1200]


def record(text, box, confidence=0.8):
    return SimpleNamespace(text=text, box=box, confidence=confidence)


def test_stroke_heading_detects_thin_one_and_common_tesseract_glyph_confusions():
    records = [
        # "一画": Tesseract sees the horizontal 一 and misreads 画 as 本.
        record("一", (489, 2245, 609, 2260), 0.95),
        record("本", (705, 2221, 817, 2316), 0.40),
        # A same-row X部 label may share the header band; it is not body text.
        record("部", (600, 2224, 660, 2310), 0.90),
        # Arabic stroke metadata must not become an auxiliary line.
        record("3", (500, 2400, 530, 2415), 0.95),
        record("画", (540, 2400, 590, 2415), 0.95),
    ]
    result = detect_dictionary_stroke_headings(records, Geometry(), character_height=84)
    assert [(item.column_index, item.stroke_count, item.top_v) for item in result] == [
        (0, 1, 2221),
    ]
    assert result[0].evidence == "一本"


def test_stroke_heading_detects_large_chinese_numeral_and_traditional_glyph():
    records = [
        record("二", (480, 1276, 600, 1364), 0.91),
        record("畫", (697, 1262, 810, 1378), 0.86),
        # Body text and an entry index on a different row do not interfere.
        record("1647", (1564, 3582, 1691, 3624), 0.99),
    ]
    result = detect_dictionary_stroke_headings(records, Geometry(), character_height=84)
    assert [(item.column_index, item.stroke_count) for item in result] == [(0, 2)]


def test_stroke_heading_accepts_dot_confusion_but_not_body_entry_index():
    records = [
        record("一", (1767, 1461, 1888, 1550), 0.91),
        record("點", (1983, 1469, 2062, 1563), 0.37),
        record("|", (2061, 1421, 2098, 1567), 0.92),
        record("1771", (1555, 1616, 1676, 1657), 0.95),
    ]
    result = detect_dictionary_stroke_headings(records, Geometry(), character_height=84)
    assert len(result) == 1
    assert result[0].column_index == 1
    assert result[0].top_v == 1461


def test_stroke_heading_supports_fourteen_split_into_two_ocr_tokens():
    records = [
        record("十", (1680, 2000, 1760, 2090), 0.9),
        record("四", (1770, 2000, 1850, 2090), 0.9),
        record("畫", (1940, 2001, 2030, 2092), 0.9),
    ]
    result = detect_dictionary_stroke_headings(records, Geometry(), character_height=84)
    assert any(item.stroke_count == 14 for item in result)


def test_section_heading_uses_first_middle_column_x_bu_label():
    records = [
        record("一部", (2041, 234, 2210, 330), 0.95),
        record("乙部", (1558, 336, 1680, 392), 0.95),
        record("二部", (1558, 1200, 1680, 1256), 0.95),
        record("部分", (1500, 100, 1600, 170), 0.9),
    ]
    result = detect_dictionary_section_heading(records, Geometry())
    assert result is not None
    assert (result.top_v, result.text) == (234, "一部")


def test_section_heading_does_not_fall_back_to_other_columns():
    records = [
        record("一部", (100, 200, 220, 260), 0.95),
        record("乙部", (2900, 300, 3010, 360), 0.95),
    ]
    assert detect_dictionary_section_heading(records, Geometry()) is None


def test_stroke_heading_accepts_large_arabic_digit_recognition_and_overlapping_boxes():
    records = [
        # On real scans Tesseract may recognize 四 as 4 and overlap adjacent boxes.
        record("4", (480, 956, 575, 1004), 0.8),
        record("畫", (533, 949, 628, 1024), 0.8),
    ]
    result = detect_dictionary_stroke_headings(records, Geometry(), character_height=84)
    assert [(item.column_index, item.stroke_count) for item in result] == [(0, 4)]


def test_stroke_heading_normalizes_quoted_numeral_and_adjacent_section_label():
    records = [
        record("“一", (300, 1000, 420, 1060), 0.8),
        record("一", (302, 1002, 418, 1062), 0.9),  # same glyph from the second OCR pass
        record("部", (430, 995, 500, 1060), 0.9),
        record("畫", (545, 1000, 650, 1070), 0.8),
        record("画", (546, 1002, 649, 1072), 0.9),  # duplicate glyph from PSM 11
        # Unrelated body text outside the numeral/glyph pair must not suppress it.
        record("本", (760, 1000, 840, 1070), 0.8),
    ]
    result = detect_dictionary_stroke_headings(records, Geometry(), character_height=84)
    assert [(item.column_index, item.stroke_count) for item in result] == [(0, 1)]


def test_stroke_heading_accepts_narrow_ocr_box_for_one_character():
    records = [
        # The scan OCR may tightly crop 一; a neighbouring 一部 label is outside
        # this numeral/glyph pair and must not suppress the actual 一画 heading.
        record("一", (274, 605, 398, 660), 0.8),
        record("部", (376, 587, 476, 687), 0.8),
        record("“一", (493, 606, 523, 657), 0.8),
        record("畫", (545, 587, 627, 687), 0.8),
    ]
    result = detect_dictionary_stroke_headings(records, Geometry(), character_height=84)
    assert [(item.column_index, item.stroke_count) for item in result] == [(0, 1)]


def test_stroke_heading_rejects_leading_zero_page_number_and_same_center_duplicate():
    records = [
        record("07", (1650, 946, 1720, 1016), 0.9),
        record("本", (2019, 946, 2106, 1033), 0.9),
        # Two OCR interpretations of one glyph at nearly the same x-center.
        record("三", (897, 2903, 959, 3044), 0.9),
        record("三", (894, 2903, 957, 2966), 0.9),
    ]
    assert detect_dictionary_stroke_headings(records, Geometry(), character_height=84) == []


def test_section_heading_uses_top_of_split_numeral_and_bu_glyphs():
    records = [
        record("一", (1500, 230, 1550, 280), 0.8),
        record("部", (1570, 240, 1630, 300), 0.9),
    ]
    result = detect_dictionary_section_heading(records, Geometry())
    assert result is not None
    assert result.top_v == 230
    assert result.evidence == "一部"


def test_stroke_heading_accepts_complete_ocr_tokens_and_deduplicates_split_pass():
    records = [
        record("十四畫", (1680, 2000, 2030, 2092), 0.97),
        record("十", (1680, 2000, 1760, 2090), 0.9),
        record("四", (1770, 2000, 1850, 2090), 0.9),
        record("畫", (1940, 2001, 2030, 2092), 0.9),
        record("三画", (400, 1100, 590, 1190), 0.91),
        record("3画", (400, 1400, 450, 1420), 0.95),
        record("一画法", (480, 1700, 760, 1790), 0.9),
    ]
    result = detect_dictionary_stroke_headings(records, Geometry())
    assert [(item.column_index, item.stroke_count) for item in result] == [(0, 3), (1, 14)]


def test_section_rejects_lone_bu_and_prose_then_accepts_split_radical():
    records = [
        record("部", (1600, 100, 1670, 180), 0.99),
        record("总部", (1600, 200, 1760, 280), 0.99),
        record("木", (1650, 330, 1730, 420), 0.9),
        record("部", (1740, 340, 1820, 420), 0.9),
        record("水部", (1650, 700, 1830, 790), 0.95),
    ]
    result = detect_dictionary_section_heading(records, Geometry())
    assert (result.text, result.top_v) == ("木部", 330)


def test_section_never_uses_lone_bu_or_guesses_even_column_middle():
    records = [record("部", (1600, 100, 1670, 180), 0.99)]
    assert detect_dictionary_section_heading(records, Geometry()) is None
    geometry = SimpleNamespace(column_starts=[50, 1354], column_widths=[1200, 1200])
    assert detect_dictionary_section_heading(
        [record("木部", (1600, 100, 1770, 180), 0.99)], geometry,
    ) is None


def test_stroke_rejects_body_word_containing_hua():
    result = detect_dictionary_stroke_headings([
        record("三", (480, 1000, 600, 1090), 0.95),
        record("画法", (620, 1000, 800, 1090), 0.95),
    ], Geometry())
    assert result == []
