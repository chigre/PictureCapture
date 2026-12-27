from __future__ import annotations

"""Pure review text, range, and OCR-candidate presentation helpers."""

from bisect import bisect_left, bisect_right
import difflib
import re
import unicodedata

from ..models import AppSettings, Entry as WordEntry


def _review_editor_font_size(settings: AppSettings) -> int:
    """Review text font is fixed; image zoom must not resize editor typography."""
    return max(5, int(settings.review_entry_font_size))


def _entry_font_spec(family: str, size: int, bold: bool = False, italic: bool = False) -> tuple:
    """Return a Tk font tuple while keeping main/review typography independent."""
    styles: list[str] = []
    if bold:
        styles.append("bold")
    if italic:
        styles.append("italic")
    return (str(family or "TkDefaultFont"), int(size), *styles)


_ASCII_REVIEW_DROP = str.maketrans("", "", "".join(
    ch for ch in map(chr, range(128))
    if ch.isspace() or unicodedata.category(ch).startswith(("P", "Z"))
))


def _review_similarity_key(value: object) -> str:
    """Normalize a review/OCR string for visual similarity comparison.

    Full/half-width forms and case are normalized, while whitespace and
    punctuation are ignored. Letters (including accents), CJK characters and
    digits remain significant.
    """
    raw = str(value or "")
    if raw.isascii():
        # NFKC is identity for ASCII; casefold is lowercase. Keep symbols
        # (e.g. +, $, =) that the historical Unicode category filter keeps.
        text = raw.lower()
        return text if text.isalnum() else text.translate(_ASCII_REVIEW_DROP)
    text = unicodedata.normalize("NFKC", raw).casefold()
    kept: list[str] = []
    for ch in text:
        category = unicodedata.category(ch)
        if ch.isspace() or category.startswith("P") or category.startswith("Z"):
            continue
        kept.append(ch)
    return "".join(kept)


def _review_text_similarity(left: object, right: object) -> float | None:
    """Return 0..1 OCR/editor similarity, or None when either side is blank."""
    a = _review_similarity_key(left)
    b = _review_similarity_key(right)
    if not a or not b:
        return None
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _focused_review_character_tokens(value: object) -> tuple[str, ...]:
    """Parse comma-separated focused-review character tokens deterministically."""
    parts = [
        token.strip()
        for token in re.split(r"[,，]+", str(value or ""))
        if token.strip()
    ]
    return tuple(dict.fromkeys(parts))


def _focused_review_page_indices(value: object, total: int) -> list[int]:
    """Parse 1-based ranges such as 1-20,25,30-35; blank means all pages."""
    total = max(0, int(total))
    text = str(value or "").strip()
    if not text:
        return list(range(total))
    result: set[int] = set()
    for token in re.split(r"[,，;；\s]+", text):
        token = token.strip()
        if not token:
            continue
        match = re.fullmatch(r"(\d+)\s*[-–—~～]\s*(\d+)", token)
        if match:
            start, end = int(match.group(1)), int(match.group(2))
            if end < start:
                start, end = end, start
            if start < 1 or end > total:
                raise ValueError(f"页面范围必须在 1–{total} 内。")
            result.update(range(start - 1, end))
            continue
        if not token.isdigit():
            raise ValueError("页面范围格式示例：1-20,25,30-35；留空表示全部页面。")
        page = int(token)
        if page < 1 or page > total:
            raise ValueError(f"页面范围必须在 1–{total} 内。")
        result.add(page - 1)
    return sorted(result)


def _focused_review_is_single_character(value: object) -> bool:
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    return len([char for char in text if not char.isspace()]) == 1


def candidate_source_xy(candidate, *, default_x=0, default_y=0):
    """Decode optional coordinates without treating corrupt values as positions."""
    if not isinstance(candidate, dict):
        return None
    try:
        return int(candidate.get("source_x", default_x)), int(candidate.get("source_y", default_y))
    except (TypeError, ValueError, OverflowError):
        return None


_NATIVE_CANDIDATE_SOURCE_XY = candidate_source_xy


def candidate_y_index(candidates):
    """Build a render-local index only for unambiguous native coordinates.

    Missing coordinates historically default to each queried Entry. Alternate
    mappings, coordinate types or decoders keep the original full scan.
    """
    if (candidate_source_xy is not _NATIVE_CANDIDATE_SOURCE_XY
            or type(candidates) is not list or len(candidates) < 64):
        return None
    rows = []
    for ordinal, candidate in enumerate(candidates):
        if (type(candidate) is not dict
                or type(candidate.get("source_x")) is not int
                or type(candidate.get("source_y")) is not int):
            return None
        rows.append((candidate["source_y"], ordinal, candidate))
    rows.sort(key=lambda row: (row[0], row[1]))
    return tuple(row[0] for row in rows), rows


def candidates_in_y_range(index, y, tolerance):
    """Preserve original list order, including exact score ties."""
    levels, rows = index
    start = bisect_left(levels, y - tolerance)
    stop = bisect_right(levels, y + tolerance)
    selected = sorted(rows[start:stop], key=lambda row: row[1])
    return (row[2] for row in selected)


def _candidate_for_entry_from_list(
    entry: WordEntry, candidates: list[dict], *, y_tolerance: int,
) -> dict | None:
    """Match one PDIC row to OCR metadata using original-image X/Y."""
    if entry.candidate_id:
        for candidate in candidates:
            if isinstance(candidate, dict) and str(candidate.get("candidate_id", "")) == entry.candidate_id:
                return candidate if candidate_source_xy(candidate, default_x=entry.x, default_y=entry.y) is not None else None
    nearby: list[tuple[float, dict]] = []
    tolerance = max(4, int(y_tolerance))
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("position_variant") or "refined") == "original":
            continue
        xy = candidate_source_xy(candidate, default_x=entry.x, default_y=entry.y)
        if xy is None:
            continue
        dx, dy = abs(xy[0] - int(entry.x)), abs(xy[1] - int(entry.y))
        if dx <= 20 and dy <= tolerance:
            nearby.append((dy + dx * 0.1, candidate))
    return min(nearby, key=lambda item: item[0])[1] if nearby else None

_NATIVE_ENTRY_CANDIDATE_MATCHER = _candidate_for_entry_from_list


def prepare_focused_candidate_matcher(candidates, matcher, *, y_tolerance):
    """Reuse one private page index without changing the legacy match policy.

    Only the native matcher and ordinary integer-coordinate JSON rows qualify.
    The scan owns its candidate list for the lifetime of this callable. An
    explicit candidate ID still selects the first original list occurrence,
    even outside the geometry window. All other cases keep the old scan.
    """
    def fallback(entry):
        return matcher(entry, candidates, y_tolerance=y_tolerance)

    if matcher is not _NATIVE_ENTRY_CANDIDATE_MATCHER or type(y_tolerance) is not int:
        return fallback
    index = candidate_y_index(candidates)
    if index is None:
        return fallback
    first_by_id = {}
    for candidate in candidates:
        cid = candidate.get("candidate_id", "")
        if type(cid) is not str:
            return fallback
        if cid:
            first_by_id.setdefault(cid, candidate)
    tolerance = max(4, y_tolerance)

    def match(entry):
        if (candidate_source_xy is not _NATIVE_CANDIDATE_SOURCE_XY
                or type(entry.x) is not int or type(entry.y) is not int
                or type(entry.candidate_id) is not str):
            return fallback(entry)
        if entry.candidate_id in first_by_id:
            return first_by_id[entry.candidate_id]
        # Keep original candidate order and delegate all scoring, variant
        # rejection and tie-breaking to the existing matcher.
        nearby = list(candidates_in_y_range(index, entry.y, tolerance))
        return matcher(entry, nearby, y_tolerance=y_tolerance)

    return match


def _candidate_word_for_ocr_source(candidate: dict | None, source: str) -> str:
    """Return the OCR lemma for one explicit review comparison source."""
    if not candidate:
        return ""
    key = str(source or "fusion").strip().lower()
    if key == "fusion":
        return str(candidate.get("word") or "").strip()
    side = candidate.get(key, {}) or {}
    if not isinstance(side, dict):
        return ""
    return str(side.get("lemma") or "").strip()


def _review_similarity_color(score: float | None) -> str:
    """Semantic background colour for one OCR option in the review panel."""
    if score is None:
        return "#f2f2f2"
    if score >= 0.98:
        return "#b7e1cd"
    if score >= 0.85:
        return "#d9ead3"
    if score >= 0.65:
        return "#fff2cc"
    if score >= 0.40:
        return "#fce5cd"
    return "#f4cccc"



def _has_distinct_ocr_alternatives(candidate: dict | None) -> bool:
    """Display an OCR-choice menu only for two distinct recognized texts.

    The fusion/final word is never a separate OCR-engine observation.
    Do not count that duplicate as an additional OCR result. Preserve the
    original engine rows and final result for genuinely divergent candidates.
    A text difference must be real, not whitespace around identical text.
    """
    if not isinstance(candidate, dict):
        return False
    words: set[str] = set()
    for engine in ("paddle", "tesseract", "lens"):
        evidence = candidate.get(engine)
        if not isinstance(evidence, dict):
            continue
        value = str(evidence.get("lemma") or "").strip()
        if value:
            words.add(value)
    # The fused/manual-final word is not a separate OCR engine result.
    # An edited final value must not turn a single-engine page into a
    # misleading "multiple OCR results available" selector.
    return len(words) > 1


def _candidate_choice_rows(candidate: dict | None) -> list[tuple[str, str, str, float | None, bool]]:
    """Return compact, deterministic OCR choices for one review candidate.

    The last boolean marks the fused/final row.  Engine rows are deliberately
    retained even when they recognize the same lemma: seeing agreement between
    PaddleOCR, Tesseract and Lens is useful context when editing on the page.
    """
    if not isinstance(candidate, dict) or not candidate:
        return []
    rows: list[tuple[str, str, str, float | None, bool]] = []
    for engine, label in (("paddle", "PaddleOCR"), ("tesseract", "Tesseract"), ("lens", "Google Lens")):
        side = candidate.get(engine, {}) or {}
        if not isinstance(side, dict):
            continue
        word = str(side.get("lemma") or "").strip()
        if not word:
            continue
        confidence = side.get("confidence")
        try:
            confidence_value = float(confidence) if confidence is not None else None
        except (TypeError, ValueError, OverflowError):
            confidence_value = None
        rows.append((engine, label, word, confidence_value, False))
    final_word = str(candidate.get("word") or "").strip()
    if final_word:
        rows.append((str(candidate.get("final_engine") or "fusion"), "融合结果", final_word, None, True))
    return rows
