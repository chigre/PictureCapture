"""Same-coordinate Main OCR text choices use the existing page save owners.

The candidate's optional diagnostics never authorize a geometry change. Keep
the original candidate until its manual record has been staged against the
old source, and never publish that record ahead of the selected PDIC text.
"""
from __future__ import annotations

import json

from ..io.formats import canonical_pdic_word, parse_pdic_bytes, pdic_path
from ..ocr.entry_metadata_matching import optional_ocr_number
from ..proofreading.main_editor_sync import _editor_destroyed
from ..proofreading.main_ocr_choice_guard import _ChoicePin, _ChoiceRetry, _pinned_choice
from ..proofreading.save_notices import manual_selection_pending
from ..proofreading.text_helpers import _candidate_choice_rows, candidate_source_xy
from ..proofreading.transactions import _bytes_or_absent, _marker_present, _recovery_path


def _live_owner(app, entry, editor, candidate):
    if (app.current_page is None or not any(row is entry for row in app.entries)
            or _editor_destroyed(editor)):
        raise RuntimeError("OCR 菜单已失效，请从当前词条重新选择")
    editors = [widget for widget, row in app.entry_editor_bindings
               if row is entry and not _editor_destroyed(widget)]
    if len(editors) != 1 or editors[0] is not editor:
        raise RuntimeError("OCR 词条编辑框归属不唯一")
    cid = str(candidate.get("candidate_id") or "")
    matches = [row for row in app.ocr_review_candidates
               if isinstance(row, dict) and str(row.get("candidate_id") or "") == cid]
    owners = [row for row in app.entries if str(row.candidate_id or "") == cid]
    xy = (entry.x, entry.y)
    if (not cid or len(matches) != 1 or matches[0] is not candidate
            or (owners and (len(owners) != 1 or owners[0] is not entry))
            or (not owners and (entry.candidate_id
                                or type(candidate.get("source_x")) is not int
                                or type(candidate.get("source_y")) is not int
                                or candidate_source_xy(candidate) != xy))
            or sum((row.x, row.y) == xy for row in app.entries) != 1):
        raise RuntimeError("OCR 候选与词条归属不唯一；可直接编辑原词")
    return cid


def _review_input(app, entry):
    review = getattr(app, "review_window", None)
    if review is None or _editor_destroyed(review) or getattr(review, "_filter_rows_active", False):
        return None
    from ..proofreading.direct_review_save import current_review_rows
    return next(var for row, var in zip(current_review_rows(review), review.vars) if row is entry)


def _set_text(widget, word):
    widget.delete(0, "end")
    widget.insert(0, word)
    widget.icursor("end")


def _saved_word(path, raw, xy, word):
    if raw is None:
        return False
    matches = [row for row in parse_pdic_bytes(path, raw) if (row.x, row.y) == xy]
    return len(matches) == 1 and matches[0].word == word


def _candidate_source_for_staging(app, candidate, cid, persisted):
    """Reopening keeps raw OCR evidence; prove a newer manual source by PDIC.

    The existing strict manual-record preflight still runs. A detached
    candidate may present the already committed word only if the durable
    single same-coordinate PDIC row independently confirms that decision.
    Never change the original candidate just to get past source validation.
    """
    prior = app._read_manual_overrides()["overrides"].get(cid)
    if (isinstance(prior, dict) and prior.get("word") != candidate.get("word")
            and prior.get("selected") is True and isinstance(prior.get("word"), str)
            and isinstance(prior.get("engine"), str)
            and len(persisted) == 1 and persisted[0].word == prior["word"]):
        return {**candidate, "word": prior["word"]}
    return candidate


def _metadata(entry, candidate, cid, engine, word):
    side = candidate.get(engine) if engine in ("paddle", "tesseract", "lens") else None
    confidence = optional_ocr_number(side.get("confidence")) if isinstance(side, dict) else None
    score = optional_ocr_number(side.get("score")) if isinstance(side, dict) else None
    raw_issues = candidate.get("issue_types")
    issues = [x for x in raw_issues if isinstance(x, str)] if isinstance(raw_issues, list) else []
    if "MANUAL_OVERRIDE" not in issues:
        issues.append("MANUAL_OVERRIDE")
    entry.confidence = confidence
    entry.parser_score = score
    entry.ocr_source = entry.final_engine = engine
    entry.manually_selected = True
    entry.candidate_id = cid
    entry.issue_type = ",".join(issues)
    candidate.update(word=word, final_engine=engine, selected=True,
                     confidence=confidence, score=score,
                     decision_reason="main_view_ocr_choice", issue_types=issues)


def _retry_manual_record(app, page, entry, candidate, cid, engine, word, editor, deps):
    """Retry only our known, already committed text; do not write PDIC again."""
    receipt = app.__dict__.get("_main_ocr_choice_retry")
    if receipt is None:
        return False
    if not manual_selection_pending(app) and not app.__dict__.get("_deferred_save_uncertain", False):
        # An explicit recovery/reload already resolved the old operation.
        app.__dict__.pop("_main_ocr_choice_retry", None)
        return False
    from .review_selection_workflow import _restore_pending_manual
    saved_pdic, path, encoded = receipt.pdic_bytes, receipt.manual_path, receipt.manual_bytes
    if (receipt.project_id != id(app.project) or page != receipt.page or receipt.entry_id != id(entry)
            or receipt.candidate_id != id(candidate) or (receipt.engine, receipt.word) != (engine, word)
            or canonical_pdic_word(editor.get()) != word or entry.word != word
            or _bytes_or_absent(pdic_path(page)) != saved_pdic
            or not _saved_word(pdic_path(page), saved_pdic, (entry.x, entry.y), word)
            or _marker_present(_recovery_path(page))):
        raise RuntimeError("先前 OCR 人工选择记录尚未核对；请保留文字并核对当前文件")
    var = _review_input(app, entry)
    if var is not None and canonical_pdic_word(var.get()) != word:
        raise RuntimeError("校对窗口有新的人工文字；请先核对未确认的 OCR 选择记录")
    pending = app.__dict__.get("_pending_manual_override_payload")
    actual_manual = _bytes_or_absent(path)
    if manual_selection_pending(app):
        if (app.__dict__.get("_pending_manual_override_path") != path or not isinstance(pending, dict)
                or json.dumps(pending, ensure_ascii=False, indent=2).encode("utf-8") != encoded):
            raise RuntimeError("OCR 待确认记录来源已变化")
        if actual_manual != encoded:
            # Reuse exact source guard during the manual-only retry too.
            pin = _ChoicePin(app, page, entry, (entry.x, entry.y), word, saved_pdic, saved_pdic)
            with _pinned_choice(pin):
                app._flush_pending_manual_override()
    elif actual_manual != encoded:
        raise RuntimeError("OCR 待确认记录来源已变化")
    if (_bytes_or_absent(path) != encoded
            or _bytes_or_absent(pdic_path(page)) != saved_pdic):
        raise RuntimeError("OCR 原词或人工选择记录仍未确认")
    # A writer may have replaced the full intended payload before raising.
    # Only exact verified bytes permit consuming this receipt.
    _restore_pending_manual(app, {})
    app.__dict__.pop("_main_ocr_choice_retry", None)
    app.__dict__["_deferred_save_uncertain"] = False
    _metadata(entry, candidate, cid, engine, word)
    try:
        app._style_entry_editor(editor, entry, word)
    except (deps.tk.TclError, RuntimeError):
        app.status_var.set("OCR 人工选择记录已确认，原词已保存；界面刷新未确认")
    else:
        app.status_var.set("OCR 人工选择记录已确认，原词已保存")
    return True


def fill_main_ocr_choice(app, deps, entry, editor, candidate, engine, raw_word):
    """Apply the live menu action, preserving distinct human drafts."""
    from .review_selection_workflow import (
        _manual_override_preflight, _remember_pending_manual, _restore_pending_manual,
    )

    if not app._claim_page_for_manual_edit():
        return
    tk = deps.tk
    page = app.current_page
    pin = None
    before_manual = None
    pending_before = None
    staged = False
    encoded = None
    var = None
    before_review = None
    try:
        cid = _live_owner(app, entry, editor, candidate)
        word = canonical_pdic_word(str(raw_word))
        if not word or not any(e == engine and canonical_pdic_word(w) == word
                               for e, _label, w, _confidence, _final in _candidate_choice_rows(candidate)):
            raise RuntimeError("OCR 菜单选项已变化，请重新选择")
        if _retry_manual_record(app, page, entry, candidate, cid, engine, word, editor, deps):
            return
        if app.__dict__.get("_deferred_save_uncertain", False):
            raise RuntimeError("先前保存未确认，请核对当前文件")
        if _marker_present(_recovery_path(page)):
            raise RuntimeError("存在未完成的文件写入恢复标记")
        previous_word = str(entry.word)
        before_editor = str(editor.get())
        var = _review_input(app, entry)
        before_review = str(var.get()) if var is not None else None
        allowed = {canonical_pdic_word(previous_word), word}
        if (canonical_pdic_word(before_editor) not in allowed
                or (before_review is not None and canonical_pdic_word(before_review) not in allowed)):
            raise RuntimeError("本词条有不同的未保存人工文字；已保留，请先核对后选择 OCR")
        path = pdic_path(page)
        manual_path = app._manual_selection_path()
        if manual_path is None or app.__dict__.get("_pending_manual_override_path") not in (None, manual_path):
            raise RuntimeError("当前人工选择来源未确认")
        before_pdic = _bytes_or_absent(path)
        before_manual = _bytes_or_absent(manual_path)
        # If an existing row differs from the live original, a separate
        # editor or disk revision has not yet been acknowledged.
        persisted = []
        if before_pdic is not None:
            persisted = [row for row in parse_pdic_bytes(path, before_pdic)
                         if (row.x, row.y) == (entry.x, entry.y)]
            if len(persisted) > 1 or (persisted and persisted[0].word != canonical_pdic_word(previous_word)):
                raise RuntimeError("PDIC 当前词条来源已变化，请先保存或重新核对")
        source_candidate = _candidate_source_for_staging(app, candidate, cid, persisted)
        if not _manual_override_preflight(app, source_candidate):
            raise RuntimeError("人工选择来源未确认")
        if _bytes_or_absent(manual_path) != before_manual:
            raise RuntimeError("人工选择来源在准备期间改变，未保存")
        pending_before = _remember_pending_manual(app)
        pin = _ChoicePin(app, page, entry, (entry.x, entry.y), word, before_pdic)
        # The previous candidate is deliberately untouched at this boundary.
        with _pinned_choice(pin):
            app._write_manual_override(source_candidate, selected=True, word=word, engine=engine, defer=True)
            staged = True
            if app._pending_manual_override_origin != (manual_path.resolve(), before_manual):
                raise RuntimeError("人工选择来源在暂存期间改变，未保存")
            encoded = json.dumps(app._pending_manual_override_payload, ensure_ascii=False, indent=2).encode("utf-8")
            if var is not None and str(var.get()) != word:
                var.set(word)
            if str(editor.get()) != word:
                _set_text(editor, word)
            if str(editor.get()) != word or (var is not None and str(var.get()) != word):
                raise RuntimeError("OCR 文本编辑框未能接收完整文字")
            app.save_pdic(silent=True)
        saved_pdic = _bytes_or_absent(path)
        if (pin.expected_pdic is None or saved_pdic != pin.expected_pdic
                or not _saved_word(path, saved_pdic, pin.xy, word)
                or _bytes_or_absent(manual_path) != encoded or manual_selection_pending(app)):
            raise RuntimeError("OCR 选择的原词或人工记录未确认")
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError, OverflowError, tk.TclError) as exc:
        if pin is not None and pending_before is not None:
            try:
                same_page = app.current_page == page and any(r is entry for r in app.entries)
                actual_pdic = _bytes_or_absent(path)
                actual_manual = _bytes_or_absent(manual_path)
                unchanged = (same_page and actual_pdic == pin.pdic_before and actual_manual == before_manual
                             and not _marker_present(_recovery_path(page))
                             and not app.__dict__.get("_deferred_save_uncertain", False))
                if unchanged:
                    _restore_pending_manual(app, pending_before)
                    # Restore only this action's target, never unrelated/newer drafts.
                    if var is not None and str(var.get()) == word:
                        var.set(before_review)
                    if str(editor.get()) == word and str(editor.get()) != before_editor:
                        _set_text(editor, before_editor)
                    if entry.word == word:
                        entry.word = previous_word
                else:
                    app.__dict__["_deferred_save_uncertain"] = True
                    if (staged and same_page and encoded is not None and pin.expected_pdic is not None
                            and actual_pdic == pin.expected_pdic
                            and not _marker_present(_recovery_path(page))
                            and _saved_word(path, actual_pdic, pin.xy, word)):
                        # Actual PDIC is authoritative. Preserve its confirmed
                        # human text and allow a same-choice manual-only retry.
                        entry.word = word
                        _metadata(entry, candidate, cid, engine, word)
                        if actual_manual == encoded and not manual_selection_pending(app):
                            app.__dict__["_deferred_save_uncertain"] = False
                            app.status_var.set("OCR 原词和人工记录已保存；附属界面或状态未确认")
                            return
                        app.__dict__["_main_ocr_choice_retry"] = _ChoiceRetry(
                            id(app.project), page, id(entry), id(candidate), engine, word,
                            actual_pdic, manual_path, encoded,
                        )
                        app.status_var.set("原词已保存，人工选择记录未确认；请重选同一 OCR 候选重试，勿切页")
                        return
                    app.status_var.set("OCR 保存结果未确认；请保留输入并核对文件后重试")
                    return
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError, tk.TclError):
                app.__dict__["_deferred_save_uncertain"] = True
                app.status_var.set("OCR 保存结果未确认；请保留输入并核对文件后重试")
                return
        if pin is None and app.__dict__.get("_main_ocr_choice_retry") is not None:
            app.status_var.set(f"先前 OCR 原词已保存，人工选择记录仍未确认；保留输入并核对后重试：{exc}")
        else:
            app.status_var.set(f"OCR 选择未保存，人工输入仍保留：{exc}")
        return
    entry.word = word
    _metadata(entry, candidate, cid, engine, word)
    from ..proofreading.typed_word_save import complete_explicit_choice
    complete_explicit_choice(app, entry)
    try:
        app._style_entry_editor(editor, entry, word)
        editor.focus_set()
    except (tk.TclError, RuntimeError):
        app.status_var.set("OCR 原词和人工记录已保存；界面刷新未确认")
        return
    from ..proofreading.save_notices import review_save_warning_suffix
    app.status_var.set(f"已填入 OCR 结果：{word}" + review_save_warning_suffix(app))
