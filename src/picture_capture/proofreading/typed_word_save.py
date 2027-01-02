"""Provenance for text actually typed by a human, subordinate to PDIC.

Never publish a selection from a FocusOut or a text preview. The existing
page save owners supply the final word/coordinate snapshot and call this
optional publication only after the PDIC write. The raw OCR cache is immutable.
"""
from __future__ import annotations

from dataclasses import dataclass
import json

from ..io.formats import canonical_pdic_word, parse_pdic_bytes, pdic_path
from . import transactions
from .main_ocr_choice_guard import _active_choice
from .save_notices import add_review_save_warning, clear_review_save_warning, manual_selection_pending

WARNING = "原词已保存；OCR人工文字记录未确认，重新识别前请核对或重试保存。"
_KEY = "_typed_word_intents"
_UNREAD = object()


@dataclass
class _Intent:
    row: object
    original: str
    xy: tuple[int, int]
    cid: str
    confirmed: str | None = None


@dataclass
class _Plan:
    page: object
    project: object
    expected: bytes
    intents: tuple
    path: object = None
    before: bytes | None = None
    encoded: bytes | None = None
    records: tuple = ()
    blocked: bool = False


def _current_intents(app):
    state = vars(app)
    project, page = state.get("project"), state.get("current_page")
    saved = state.get(_KEY)
    if saved is not None and (saved[0] is not project or saved[1] != page):
        state.pop(_KEY, None)
        saved = None
    return saved[2] if saved is not None else {}


def note_typed_word(app, row, text):
    """Record actual editable-row intent, never an explicit OCR menu action."""
    cid = str(getattr(row, "candidate_id", "") or "")
    if not cid or canonical_pdic_word(text) == canonical_pdic_word(row.word):
        return
    pin = _active_choice.get()
    if pin is not None and pin.app is app and pin.entry is row:
        return
    state = vars(app)
    project, page = state.get("project"), state.get("current_page")
    if project is None or page is None or not callable(getattr(app, "_manual_selection_path", None)):
        return
    intents = _current_intents(app)
    intents.setdefault(id(row), _Intent(row, canonical_pdic_word(row.word), (row.x, row.y), cid))
    state[_KEY] = (project, page, intents)


def prepare_typed_words(app, page, rows, expected=None, *, old_pdic=_UNREAD):
    """Collect only known live typed changes; failed optional evidence is inert."""
    intents = _current_intents(app)
    if not intents:
        return None
    live = tuple(app.entries)
    candidates = tuple(getattr(app, "ocr_review_candidates", ()))
    planned = []
    unbound = False
    for key, intent in tuple(intents.items()):
        if not any(r is intent.row for r in live):
            intents.pop(key, None)
            continue
        matches = [r for r in rows if (r.x, r.y) == intent.xy]
        if (len(matches) != 1 or (intent.row.x, intent.row.y) != intent.xy
                or matches[0].candidate_id != intent.cid
                or sum((r.x, r.y) == intent.xy for r in live) != 1
                or sum(r.candidate_id == intent.cid for r in live) != 1):
            unbound = True
            continue
        word = canonical_pdic_word(matches[0].word)
        if word == intent.original and intent.confirmed is None:
            intents.pop(key, None)
            continue
        planned.append((intent, word))
    if not planned and not unbound:
        return None
    try:
        if expected is None:
            from ..io.formats import native_text_bytes, serialize_pdic_text
            expected = native_text_bytes(serialize_pdic_text(rows, int(app.image.width), app.pages_tuple()))
        plan = _Plan(page, app.project, expected, tuple(planned), blocked=unbound)
        if manual_selection_pending(app):
            # Explicit geometry/menu selection owns its staged payload. Do not
            # add unrelated records to or replace that transaction's bytes.
            plan.blocked = True
            return plan
        old = transactions._bytes_or_absent(pdic_path(page)) if old_pdic is _UNREAD else old_pdic
        prior_rows = parse_pdic_bytes(pdic_path(page), old) if old is not None else []
        path = app._manual_selection_path()
        if path is None:
            plan.blocked = True
            return plan
        from .manual_selection_source import _validated_manual_selection
        before, payload = _validated_manual_selection(path, page.stem)
        records = []
        for intent, word in planned:
            old_matches = [r for r in prior_rows if (r.x, r.y) == intent.xy]
            matches = [c for c in candidates if isinstance(c, dict) and c.get("candidate_id") == intent.cid]
            if len(old_matches) != 1 or len(matches) != 1:
                plan.blocked = True
                continue
            candidate = matches[0]
            if (type(candidate.get("source_x")) is not int
                    or type(candidate.get("source_y")) is not int
                    or (candidate["source_x"], candidate["source_y"]) != intent.xy
                    or old_matches[0].word not in (intent.original, intent.confirmed, word)):
                plan.blocked = True
                continue
            prior = payload["overrides"].get(intent.cid)
            if prior is not None and (
                not isinstance(prior, dict) or set(prior) - {"selected", "word", "engine"}
                or prior.get("selected") is not True or not isinstance(prior.get("word"), str)
                or not isinstance(prior.get("engine"), str)
                or canonical_pdic_word(prior["word"]) not in (intent.original, intent.confirmed, word)
            ):
                plan.blocked = True
                continue
            payload["overrides"][intent.cid] = {"selected": True, "word": word, "engine": "manual"}
            records.append((intent, word, candidate))
        if records:
            payload["page"] = page.stem
            plan.path, plan.before = path, before
            plan.encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf8")
            plan.records = tuple(records)
        return plan
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, OverflowError):
        # Optional evidence cannot veto ordinary manual PDIC persistence.
        return _Plan(page, app.project, expected, tuple(planned), blocked=True)


def finish_typed_words(app, plan):
    """Verify the committed word first, then publish optional exact records."""
    if plan is None:
        return False
    failed = plan.blocked
    try:
        if (app.project is not plan.project or app.current_page != plan.page
                or plan.expected is None
                or transactions._bytes_or_absent(pdic_path(plan.page)) != plan.expected):
            raise RuntimeError("typed PDIC not confirmed")
        for intent, word in plan.intents:
            row = intent.row
            if not any(r is row for r in app.entries) or (row.x, row.y) != intent.xy:
                raise RuntimeError("typed row moved")
            # A confirmed intermediate PDIC word remains an admissible
            # witness if the optional file failed and the user types again.
            intent.confirmed = word
            if canonical_pdic_word(row.word) == word:
                row.confidence = None
                row.parser_score = None
                row.ocr_source = row.final_engine = "manual"
                row.manually_selected = True
                row.alphabetical_warning = ""
        if plan.encoded is not None:
            for intent, word, candidate in plan.records:
                if (not any(c is candidate for c in app.ocr_review_candidates)
                        or canonical_pdic_word(intent.row.word) != word):
                    raise RuntimeError("typed row or candidate changed")
            if (manual_selection_pending(app)
                    or transactions._bytes_or_absent(plan.path) != plan.before):
                raise RuntimeError("manual selection changed")
            if plan.encoded != plan.before:
                transactions._atomic_bytes(plan.path, plan.encoded)
            if (transactions._bytes_or_absent(plan.path) != plan.encoded
                    or transactions._bytes_or_absent(pdic_path(plan.page)) != plan.expected):
                raise RuntimeError("manual selection not confirmed")
            intents = _current_intents(app)
            for intent, word, candidate in plan.records:
                issues = candidate.get("issue_types")
                issues = [i for i in issues if isinstance(i, str)] if isinstance(issues, list) else []
                if "MANUAL_OVERRIDE" not in issues:
                    issues.append("MANUAL_OVERRIDE")
                candidate.update(word=word, selected=True, final_engine="manual",
                                 confidence=None, score=None, manual_override=True,
                                 decision_reason="manual_override", issue_types=issues)
                intent.row.issue_type = ",".join(issues)
                intents.pop(id(intent.row), None)
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
        failed = True
    if failed:
        add_review_save_warning(app, WARNING)
        # Main silent saves otherwise don't present their optional warning.
        status = vars(app).get("status_var")
        try:
            if status is not None:
                status.set(WARNING)
        except Exception:
            pass
    else:
        clear_review_save_warning(app, WARNING)
        status = vars(app).get("status_var")
        try:
            if status is not None and status.get() == WARNING:
                status.set("原词和OCR人工文字记录已保存。")
        except Exception:
            pass
    return failed


def complete_explicit_choice(app, chosen):
    """A verified menu choice supersedes its own draft, not other typed rows."""
    intents = _current_intents(app)
    intents.pop(id(chosen), None)
    if intents:
        finish_typed_words(app, prepare_typed_words(app, app.current_page, app.entries))


def restore_typed_metadata(app, path, candidates):
    """A persisted manual record may annotate only its exact durable PDIC row."""
    if not candidates:
        return
    try:
        from .manual_selection_source import _validated_manual_selection
        source, payload = _validated_manual_selection(path, app.current_page.stem)
        if source is None:
            return
        from collections import defaultdict
        candidate_index, row_index, owner_index = defaultdict(list), defaultdict(list), defaultdict(list)
        for candidate in candidates:
            if isinstance(candidate, dict) and candidate.get("candidate_id"):
                candidate_index[str(candidate["candidate_id"])].append(candidate)
        for row in app.entries:
            row_index[(row.x, row.y)].append(row)
            if row.candidate_id:
                owner_index[row.candidate_id].append(row)
        for cid, record in payload["overrides"].items():
            if (not isinstance(record, dict) or set(record) - {"selected", "word", "engine"}
                    or record.get("selected") is not True or record.get("engine") != "manual"
                    or not isinstance(record.get("word"), str) or len(candidate_index[cid]) != 1):
                continue
            candidate = candidate_index[cid][0]
            x, y = candidate.get("source_x"), candidate.get("source_y")
            if type(x) is not int or type(y) is not int or len(row_index[(x, y)]) != 1:
                continue
            row = row_index[(x, y)][0]
            if (row.candidate_id not in ("", cid)
                    or any(owner is not row for owner in owner_index[cid])
                    or canonical_pdic_word(row.word) != canonical_pdic_word(record["word"])):
                continue
            row.candidate_id = cid
            row.confidence = None
            row.parser_score = None
            row.ocr_source = row.final_engine = "manual"
            row.manually_selected = True
            row.alphabetical_warning = ""
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, RecursionError):
        # Optional history does not prevent ordinary page adoption.
        return
