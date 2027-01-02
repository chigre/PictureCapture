"""Dictionary-specific OCR anchors for automatic auxiliary and SECTION lines.

The helper/SECTION lines are deliberately separate from PDIC Entry markers.
Only the visible dictionary labels (large X画 headings and the first X部
label in the middle column) are used as anchors.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
import unicodedata
from typing import Iterable


@dataclass(frozen=True, slots=True)
class DictionaryStrokeHeading:
    column_index: int
    stroke_count: int
    top_v: int
    confidence: float
    evidence: str


@dataclass(frozen=True, slots=True)
class DictionarySectionHeading:
    top_v: int
    text: str
    confidence: float

    @property
    def evidence(self) -> str:
        """OCR anchor text, matching the stroke heading evidence API."""
        return self.text


@dataclass(frozen=True, slots=True)
class _TextBox:
    text: str
    x0: int
    y0: int
    x1: int
    y1: int
    confidence: float

    @property
    def width(self) -> int:
        return max(0, self.x1 - self.x0)

    @property
    def height(self) -> int:
        return max(0, self.y1 - self.y0)

    @property
    def center_x(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def center_y(self) -> float:
        return (self.y0 + self.y1) / 2.0


_NUMERAL_CHARS = frozenset("一二三四五六七八九十0123456789—－–")
_NUMERAL_VALUES = {char: index for index, char in enumerate("一二三四五六七八九", 1)}
_STROKE_GLYPH_ALIASES = frozenset({
    "画", "畫", "点", "點", "本", "弗", "还", "還", "目", "田", "回",
    "口", "图", "圖", "加", "ey", "by", "ib", "b", "厂", "了", "四",
    "三", "—", "|b", "!b",
})
_SECTION_BODY_WORDS = frozenset({
    "部分", "部份", "干部", "全部", "内部", "局部", "部首", "部门",
})


def _normal_text(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    text = text.replace("畫", "画").replace("點", "点").replace(" ", "")
    return text.strip("()[]{}<>:;,.，。！？、；：|!！“”‘’'")


def _confidence(value: object) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if not math.isfinite(result):
        return 0.0
    if result > 1.0:
        result /= 100.0
    return max(0.0, min(1.0, result))


def _overlaps_box(left: _TextBox, right: _TextBox, *, min_fraction: float = 0.35) -> bool:
    overlap_width = max(0, min(left.x1, right.x1) - max(left.x0, right.x0))
    overlap_height = max(0, min(left.y1, right.y1) - max(left.y0, right.y0))
    overlap_area = overlap_width * overlap_height
    min_area = min(left.width * left.height, right.width * right.height)
    return min_area > 0 and overlap_area / min_area >= min_fraction


def _boxes(records: Iterable[object]) -> list[_TextBox]:
    result: list[_TextBox] = []
    for record in records:
        text = _normal_text(getattr(record, "text", ""))
        raw_box = getattr(record, "box", None)
        if not text or not isinstance(raw_box, (tuple, list)) or len(raw_box) != 4:
            continue
        try:
            x0, y0, x1, y1 = (int(round(float(value))) for value in raw_box)
        except (TypeError, ValueError, OverflowError):
            continue
        if x1 <= x0 or y1 <= y0:
            continue
        result.append(_TextBox(
            text, x0, y0, x1, y1,
            _confidence(getattr(record, "confidence", 0.0)),
        ))
    return result


def _parse_chinese_number(text: str) -> int | None:
    if not text or any(char not in _NUMERAL_CHARS for char in text):
        return None
    if text.isdigit():
        if text.startswith("0"):
            return None
        value = int(text)
        return value if 1 <= value <= 14 else None
    if text in {"—", "－", "–"}:
        return 1
    if text == "十":
        return 10
    if "十" not in text:
        if len(text) == 1:
            return _NUMERAL_VALUES.get(text)
        return None
    if text.count("十") != 1:
        return None
    tens_text, ones_text = text.split("十", 1)
    if tens_text and tens_text not in _NUMERAL_VALUES:
        return None
    if ones_text and ones_text not in _NUMERAL_VALUES:
        return None
    tens = _NUMERAL_VALUES.get(tens_text, 1)
    ones = _NUMERAL_VALUES.get(ones_text, 0)
    value = tens * 10 + ones
    return value if 10 <= value <= 14 else None


def _column_for_x(geometry, x: float) -> int | None:
    starts = list(getattr(geometry, "column_starts", ()) or ())
    widths = list(getattr(geometry, "column_widths", ()) or ())
    for index, (start, width) in enumerate(zip(starts, widths)):
        if float(start) - 2 <= x <= float(start) + float(width) + 2:
            return index
    return None


def _numeral_groups(items: list[_TextBox]) -> list[tuple[str, tuple[_TextBox, ...], int]]:
    groups: list[tuple[str, tuple[_TextBox, ...], int]] = []
    numerals = [
        item for item in items
        if item.text and all(char in _NUMERAL_CHARS for char in item.text)
    ]
    for item in numerals:
        value = _parse_chinese_number(item.text)
        if value is not None:
            groups.append((item.text, (item,), value))
    # Tesseract sometimes splits 十四 into two adjacent word boxes.
    for left in numerals:
        for right in numerals:
            if right is left or right.x0 < left.x1:
                continue
            gap = right.x0 - left.x1
            height = max(left.height, right.height, 1)
            if gap > 0.85 * height:
                continue
            if abs(left.center_y - right.center_y) > 0.75 * height:
                continue
            text = left.text + right.text
            value = _parse_chinese_number(text)
            if value is not None:
                groups.append((text, (left, right), value))
    unique: dict[tuple[int, ...], tuple[str, tuple[_TextBox, ...], int]] = {}
    for text, group, value in groups:
        key = tuple(id(item) for item in group)
        unique.setdefault(key, (text, group, value))
    return list(unique.values())


def _looks_like_stroke_glyph(item: _TextBox) -> bool:
    text = item.text.strip("()[]{}<>:;,.，。|!！")
    lowered = text.lower()
    if not text or "部" in text or len(text) > 3:
        return False
    # A literal glyph or a known single-glyph OCR confusion, not arbitrary
    # prose containing 画/点 (e.g. 画法 or 点画).
    return lowered in _STROKE_GLYPH_ALIASES


def _has_entry_index(items: list[_TextBox], center_y: float, height: float) -> bool:
    for item in items:
        if re.fullmatch(r"\d{3,5}", item.text):
            if abs(item.center_y - center_y) <= max(28.0, 0.65 * height):
                return True
    return False


def detect_dictionary_stroke_headings(
    records: Iterable[object],
    geometry,
    *,
    character_height: float = 84.0,
) -> list[DictionaryStrokeHeading]:
    """Find large, isolated X画 labels; small inline Arabic 3画 metadata is ignored."""
    boxes = _boxes(records)
    starts = list(getattr(geometry, "column_starts", ()) or ())
    widths = list(getattr(geometry, "column_widths", ()) or ())
    by_column: dict[int, list[_TextBox]] = {
        i: [] for i in range(min(len(starts), len(widths)))
    }
    for item in boxes:
        column = _column_for_x(geometry, item.center_x)
        if column is not None:
            by_column.setdefault(column, []).append(item)

    found: list[DictionaryStrokeHeading] = []
    for column, items in by_column.items():
        column_width = float(widths[column])
        # OCR can return the complete heading as a single word. Handle it
        # before pairing separate boxes; enforce the same central-band and
        # glyph-size constraints, and reject inline body-entry metadata.
        for item in items:
            if not item.text.endswith("画"):
                continue
            number_text = item.text[:-1]
            stroke_count = _parse_chinese_number(number_text)
            if stroke_count is None:
                continue
            if (item.height < max(52, round(character_height * 0.62))
                    or item.width < max(90, round(character_height * 1.1))
                    or item.width > 4.5 * max(item.height, character_height)):
                continue
            relative = item.center_x - float(starts[column])
            if not (0.28 * column_width <= relative <= 0.75 * column_width):
                continue
            if _has_entry_index(items, item.center_y, item.height):
                continue
            if any(
                other is not item and not _overlaps_box(other, item)
                and "部" not in other.text
                and any("\u3400" <= char <= "\u9fff" for char in other.text)
                and other.height >= max(40, round(character_height * 0.48))
                and abs(other.center_y - item.center_y) <= 0.55 * item.height
                and item.x0 - 0.25 * item.height <= other.center_x
                <= item.x1 + 0.25 * item.height
                for other in items
            ):
                continue
            found.append(DictionaryStrokeHeading(
                column, stroke_count, item.y0,
                max(0.55, min(0.98, item.confidence)), item.text,
            ))
        for number_text, number_boxes, stroke_count in _numeral_groups(items):
            number_left = min(item.x0 for item in number_boxes)
            number_right = max(item.x1 for item in number_boxes)
            number_top = min(item.y0 for item in number_boxes)
            number_bottom = max(item.y1 for item in number_boxes)
            number_height = max(1, number_bottom - number_top)
            is_thin_one = number_text in {"一", "1", "—", "－", "–"} and number_height <= 30
            if is_thin_one:
                if number_right - number_left < 70:
                    continue
            elif number_height < max(38, round(character_height * 0.42)) or number_right - number_left < 24:
                continue

            for glyph in items:
                if any(glyph is item for item in number_boxes):
                    continue
                if not _looks_like_stroke_glyph(glyph):
                    continue
                glyph_height = glyph.height
                if glyph_height < max(52, round(character_height * 0.62)) or glyph.width < 50:
                    continue
                gap = glyph.x0 - number_right
                if gap < -0.6 * max(number_height, glyph_height) or gap > 1.8 * max(number_height, glyph_height):
                    continue
                number_center_y = (number_top + number_bottom) / 2.0
                number_center_x = (number_left + number_right) / 2.0
                if abs(number_center_y - glyph.center_y) > 0.8 * max(number_height, glyph_height):
                    continue
                # The glyph must follow the numeral from left to right. OCR can
                # return overlapping boxes, but same-center duplicates are not X画 pairs.
                if glyph.center_x - number_center_x <= 0.15 * max(number_right - number_left, glyph.width):
                    continue
                pair_center = (number_left + glyph.x1) / 2.0
                relative_center = pair_center - float(starts[column])
                if not (0.28 * column_width <= relative_center <= 0.75 * column_width):
                    continue
                if _has_entry_index(items, (number_center_y + glyph.center_y) / 2.0,
                                    max(number_height, glyph_height)):
                    continue
                # A standalone heading is only two large glyphs. Ignore small
                # OCR punctuation/noise, but reject an extra Chinese word on
                # the same line (typical of body text or entry metadata).
                pair_left = min([glyph.x0, *(number.x0 for number in number_boxes)])
                pair_right = max([glyph.x1, *(number.x1 for number in number_boxes)])
                extra_cjk = [
                    item for item in items
                    if item is not glyph and not any(item is n for n in number_boxes)
                    and not any(_overlaps_box(item, target) for target in (*number_boxes, glyph))
                    and "部" not in item.text
                    and any("\u3400" <= char <= "\u9fff" for char in item.text)
                    and item.height >= 40
                    and abs(item.center_y - glyph.center_y) <= 0.55 * max(number_height, glyph_height)
                    and pair_left - 0.25 * max(number_height, glyph_height)
                    <= item.center_x
                    <= pair_right + 0.25 * max(number_height, glyph_height)
                ]
                if extra_cjk:
                    continue
                top_v = min(number_top, glyph.y0)
                alignment = max(
                    0.0,
                    1.0 - abs(number_center_y - glyph.center_y) / max(number_height, glyph_height, 1),
                )
                size_score = min(1.0, glyph_height / max(1.0, character_height * 1.25))
                confidence = max(0.55, min(0.98, 0.55 + 0.25 * alignment + 0.18 * size_score))
                found.append(DictionaryStrokeHeading(
                    column, stroke_count, int(round(top_v)), confidence,
                    f"{number_text}{glyph.text}",
                ))

    def heading_rank(item: DictionaryStrokeHeading) -> tuple[bool, int, float, int]:
        # An actual 画/畫 glyph takes precedence over a lookalike; when OCR
        # splits 十四, prefer the complete numeral before the same literal glyph.
        literal = item.evidence.endswith("画")
        return (literal, len(item.evidence[:-1]) if literal else 0,
                item.confidence, len(item.evidence))

    result: list[DictionaryStrokeHeading] = []
    for item in sorted(found, key=lambda value: (value.column_index, value.top_v, -value.confidence, -len(value.evidence))):
        duplicate = next((
            existing for existing in result
            if existing.column_index == item.column_index
            and abs(existing.top_v - item.top_v) <= max(16, round(character_height * 0.32))
        ), None)
        if duplicate is None:
            result.append(item)
        elif heading_rank(item) > heading_rank(duplicate):
            result[result.index(duplicate)] = item
    return sorted(result, key=lambda item: (item.column_index, item.top_v))


# Canonical Kangxi radicals and commonly printed simplified/variant forms.
# A bare 部 or prose such as 总部/南部 must not become a SECTION boundary.
_SECTION_RADICALS = frozenset(
    "一丨丶丿乙亅二亠人儿入八冂冖冫几凵刀力勹匕匚匸十卜卩厂厶又"
    "口囗土士夂夊夕大女子宀寸小尢尸屮山巛工己巾干幺广廴廾弋弓彐彡彳"
    "心戈戶手支攴文斗斤方无日曰月木欠止歹殳毋比毛氏气水火爪父爻爿片牙牛犬"
    "玄玉瓜瓦甘生用田疋疒癶白皮皿目矛矢石示禸禾穴立竹米糸缶网羊羽老而耒耳聿"
    "肉臣自至臼舌舛舟艮色艸虍虫血行衣襾見角言谷豆豕豸貝赤走足身車辛辰辵邑酉釆里"
    "金長門阜隶隹雨靑非面革韋韭音頁風飛食首香馬骨高髟鬥鬯鬲鬼魚鳥鹵鹿麥麻黃黍黑"
    "黹黽鼎鼓鼠鼻齊齒龍龜龠亻刂忄扌氵灬犭礻衤艹辶阝钅纟讠饣门马车贝见长页风飞"
    "鱼鸟卤麦黄黾齐齿龙龟户旡尣巜彑攵母罒耂西覀青镸髙斗釆采王⺮"
)


def _valid_section_prefix(text: str) -> bool:
    return (len(text) == 1 and text in _SECTION_RADICALS
            or _parse_chinese_number(text) is not None)


def detect_dictionary_section_heading(records: Iterable[object], geometry) -> DictionarySectionHeading | None:
    """Find the first X部 label in the page's middle column."""
    boxes = _boxes(records)
    starts = list(getattr(geometry, "column_starts", ()) or ())
    widths = list(getattr(geometry, "column_widths", ()) or ())
    if not starts or not widths:
        return None
    middle = min(len(starts), len(widths)) // 2
    # An even number of columns has no unique middle column. Do not guess.
    if min(len(starts), len(widths)) % 2 == 0:
        return None
    middle_boxes = [
        item for item in boxes if _column_for_x(geometry, item.center_x) == middle
    ]
    candidates: list[DictionarySectionHeading] = []
    for item in middle_boxes:
        if item.height < 32 or item.confidence < 0.05:
            continue
        relative = item.center_x - float(starts[middle])
        if not (0.08 * float(widths[middle]) <= relative <= 0.88 * float(widths[middle])):
            continue
        text = item.text
        if text in _SECTION_BODY_WORDS or not text.endswith("部"):
            continue
        if text != "部":
            if _valid_section_prefix(text[:-1]):
                candidates.append(DictionarySectionHeading(
                    item.y0, text, max(0.55, item.confidence),
                ))
            continue
        # A split radical may be non-numeric (木部, 水部, etc.).
        # Never accept a standalone 部 without a plausible preceding glyph.
        prefixes = [
            prefix for prefix in middle_boxes
            if prefix is not item
            and _valid_section_prefix(prefix.text)
            and prefix.confidence >= 0.05
            and prefix.height >= 0.16 * item.height
            and prefix.x0 < item.x0
            and prefix.center_x < item.center_x - 0.15 * max(prefix.width, item.width)
            and -0.6 * max(prefix.height, item.height) <= item.x0 - prefix.x1
            <= 1.8 * max(prefix.height, item.height)
            and abs(prefix.center_y - item.center_y) <= 0.8 * max(prefix.height, item.height)
        ]
        prefix = min(prefixes, key=lambda p: (abs(item.x0 - p.x1), -p.confidence), default=None)
        if prefix is None:
            continue
        candidates.append(DictionarySectionHeading(
            min(item.y0, prefix.y0), prefix.text + text,
            max(0.55, min(prefix.confidence, item.confidence)),
        ))
    return min(candidates, key=lambda item: (item.top_v, -item.confidence, item.text), default=None)
