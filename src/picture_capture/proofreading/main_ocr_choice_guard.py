"""Operation-local source and intended-word witnesses for Main OCR choices.

Ordinary saves without a scoped choice perform no extra file reads. The
existing PDIC and manual-record owners call these guards before publication.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json

from ..io.formats import canonical_pdic_word, native_text_bytes, pdic_path, serialize_pdic_text
from .transactions import _bytes_or_absent


@dataclass
class _ChoicePin:
    app: object
    page: object
    entry: object
    xy: tuple[int, int]
    word: str
    pdic_before: bytes | None
    expected_pdic: bytes | None = None


@dataclass(frozen=True)
class _ChoiceRetry:
    """One incomplete action: exact durable text and intended manual bytes."""
    project_id: int
    page: object
    entry_id: int
    candidate_id: int
    engine: str
    word: str
    pdic_bytes: bytes
    manual_path: object
    manual_bytes: bytes


_active_choice: ContextVar[_ChoicePin | None] = ContextVar("main_ocr_choice", default=None)


@contextmanager
def _pinned_choice(pin):
    token = _active_choice.set(pin)
    try:
        yield
    finally:
        _active_choice.reset(token)


_UNREAD = object()


def verify_main_ocr_choice_publication(app, page, entries, *, old_pdic=_UNREAD):
    """Verify the exact page and planned text before either existing writer."""
    pin = _active_choice.get()
    if pin is None or pin.app is not app:
        return
    if old_pdic is _UNREAD:
        old_pdic = _bytes_or_absent(pdic_path(page))
    if (page != pin.page or old_pdic != pin.pdic_before
            or not any(row is pin.entry for row in app.entries)
            or (pin.entry.x, pin.entry.y) != pin.xy):
        raise RuntimeError("OCR 选择的页面或 PDIC 来源已变化，未保存")
    matches = [row for row in entries if (row.x, row.y) == pin.xy]
    if len(matches) != 1 or canonical_pdic_word(matches[0].word) != pin.word:
        raise RuntimeError("OCR 选择与当前人工词条内容不一致，未保存")
    pin.expected_pdic = native_text_bytes(
        serialize_pdic_text(entries, int(app.image.width), app.pages_tuple()))


def verify_main_ocr_choice_manual_publication(app):
    """The human record may only follow the exact intended durable PDIC."""
    pin = _active_choice.get()
    if pin is None or pin.app is not app:
        # A recovered/reloaded page may attempt a legacy queued flush after
        # the original choice returned. A retained real-failure receipt must
        # still pin the durable PDIC and the exact staged manual payload.
        retry = vars(app).get("_main_ocr_choice_retry")
        if retry is None:
            return
        payload = vars(app).get("_pending_manual_override_payload")
        if (app.current_page != retry.page
                or vars(app).get("_pending_manual_override_path") != retry.manual_path
                or not isinstance(payload, dict)
                or json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8") != retry.manual_bytes
                or _bytes_or_absent(pdic_path(retry.page)) != retry.pdic_bytes):
            raise RuntimeError("先前 OCR 原词或人工选择来源已变化，未写入待确认记录")
        return
    if (app.current_page != pin.page or pin.expected_pdic is None
            or not any(row is pin.entry for row in app.entries)
            or (pin.entry.x, pin.entry.y) != pin.xy
            or _bytes_or_absent(pdic_path(pin.page)) != pin.expected_pdic):
        raise RuntimeError("OCR 原词写盘未确认，未写入人工选择记录")
