"""Ordinary ReviewWindow saves use current editor text, not historical authority.

The sidecar's source_word is only an OpenCC refresh hint. Actual file writes
remain atomic per file. Two-file writes use a transient recovery marker;
ordinary edits still require no render-time snapshot or source lease.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from tkinter import TclError
from typing import Any

from ..io.formats import canonical_pdic_word, native_text_bytes, pdic_path, serialize_pdic_text
from ..persistence.project_storage import simplified_review_path_for_image
from .simplified_review import (
    entry_key, parse_records_with_collisions, serialize_records_text,
)
from .save_notices import (
    AUXILIARY_WARNING, MAIN_EDITOR_PENDING_WARNING, ReviewEditorTextConflict,
    ReviewSaveSourceChanged, add_review_save_warning,
    flush_optional_proofreading_evidence,
    manual_selection_pending, reset_review_save_warnings, review_save_warning_suffix,
)
from .transactions import (
    _bytes_or_absent, _marker_present, _publish, _recovery_marker_unchanged,
    _recovery_path, _review_publication_lock, _stage_recovery_intent,
)


def automatic_record(review, row, original: str) -> dict:
    """An old manual correction never prevents conversion of a new original."""
    convert = getattr(review, "_auto_simplified_value", None)
    try:
        if not callable(convert):
            from ..lexicon.chinese_simplify import simplify_text
            convert = simplify_text
        converted = convert(original)
    except (ImportError, OSError, RuntimeError, ValueError):
        converted = None
    return {
        "x": int(row.x), "y": int(row.y),
        # Empty source is a retry hint, not a permission check. Store the
        # original rather than a UI error message if OpenCC is unavailable.
        "source_word": original if converted is not None else "",
        "text": original if converted is None else str(converted),
        "manual": False,
    }


def has_current_simplified_edit(review, row, original: str, shown: str, actual, manual: bool) -> bool:
    """Distinguish a current edit from a placeholder rendered for any live word."""
    model_word = str(row.word).strip()
    display = review._simplified_display_from_value
    if shown == str(display(model_word, actual, manual)).strip():
        return False
    if original != model_word and shown == str(display(original, actual, manual)).strip():
        return False
    base = str(getattr(review, "_review_render_original_words", {}).get(id(row), row.word)).strip()
    return (base in (model_word, original)
            or shown != str(display(base, actual, manual)).strip())


def matches_simplified_source(record, original: str, model_word: str) -> bool:
    """Recover an old manual source only against the canonical live display."""
    if not isinstance(record, dict):
        return False
    source = record.get("source_word")
    return source == original or (
        original == model_word and bool(record.get("manual"))
        and isinstance(source, str) and bool(source)
        and canonical_pdic_word(source) == original
    )


def current_record(
    review, index: int, row, original: str, previous, staged, *, persisted_original=None,
) -> dict:
    """Prefer newly entered simplified text; otherwise refresh changed words."""
    shown = str(review.simplified_vars[index].get()).strip()
    flags = getattr(review, "simplified_manual_flags", ())
    values = getattr(review, "simplified_actual_values", ())
    manual = bool(flags[index]) if index < len(flags) else False
    actual = values[index] if index < len(values) else None
    rendered = getattr(review, "_review_render_original_words", {})
    # A check-mark rendered before an actual main-model edit is still an
    # automatic placeholder, not a newly entered manual correction.
    base = str(rendered.get(id(row), row.word)).strip()
    persisted = original if persisted_original is None else persisted_original
    text = original if shown == "√" else shown
    # A paste/IME change can reach Save without any key callback.
    if has_current_simplified_edit(review, row, original, shown, actual, manual):
        return {"x": int(row.x), "y": int(row.y), "source_word": persisted,
                "text": persisted if shown == "√" else text, "manual": True}
    # A conversion/manual edit already staged for this exact live original
    # needs no second OpenCC call.
    model_word = str(row.word)
    if (matches_simplified_source(staged, original, model_word)
            and staged.get("text") == text and bool(staged.get("manual")) == manual
            and (manual or persisted == original)):
        return dict(staged, source_word=persisted)
    if (original != model_word or original != base or (not manual and persisted != original)
            or not matches_simplified_source(previous, original, model_word)):
        return automatic_record(review, row, persisted)
    return {"x": int(row.x), "y": int(row.y), "source_word": persisted,
            "text": persisted if actual is None or shown == "√" else text, "manual": manual}


def apply_record(review, index: int, original: str, record: dict, *, update_display=True) -> None:
    """Keep current editor metadata in sync with the value just chosen."""
    actual = record["text"]
    manual = record["manual"]
    values = getattr(review, "simplified_actual_values", ())
    flags = getattr(review, "simplified_manual_flags", ())
    if index < len(values):
        values[index] = actual
    elif isinstance(values, list) and index == len(values):
        values.append(actual)
    if index < len(flags):
        flags[index] = manual
    elif isinstance(flags, list) and index == len(flags):
        flags.append(manual)
    refresh = getattr(review, "simplified_auto_refresh_flags", ())
    if index < len(refresh):
        refresh[index] = True
    elif isinstance(refresh, list) and index == len(refresh):
        refresh.append(True)
    if not update_display:
        return
    display = review._simplified_display_from_value(original, actual, manual)
    variable = review.simplified_vars[index]
    if str(variable.get()) != str(display):
        variable.set(display)


def _finish_review_side_effects(
    review, chosen, rendered_entries, reconcile, *, canonical_editors=(), simplified_before=(),
) -> bool:
    """Keep independent post-commit updates running; evidence needs manual publication."""
    app = review.parent
    failed = False

    def attempt(callback, *args, **kwargs):
        nonlocal failed
        try:
            callback(*args, **kwargs)
            return True
        except Exception:
            failed = True
            return False

    def update_original(variable, before, word):
        # Commit the rendered spelling without producing a second preview.
        # Do not consume a new edit delivered during the publication.
        if str(variable.get()).strip() != before:
            return
        preview_source = getattr(variable, "_pc_preview_source", None)
        variable._pc_preview_source = review
        try:
            variable.set(word)
        finally:
            variable._pc_preview_source = preview_source

    def update_simplified(index, original, record):
        if simplified_before and (
            str(review.simplified_vars[index].get()) != simplified_before[index]
            or str(review.vars[index].get()).strip() != original
        ):
            # Compare the next edit with what we actually committed, not the
            # old simplified value the user may now intentionally restore.
            review._simplified_dirty_pages.add(app.current_page.stem)
            apply_record(review, index, original, record, update_display=False)
        else:
            apply_record(review, index, original, record)

    for variable, before, word in canonical_editors:
        attempt(update_original, variable, before, word)
    for index, original, record in chosen:
        attempt(update_simplified, index, original, record)
    try:
        reconcile(app, rendered_entries)
    except ReviewEditorTextConflict:
        add_review_save_warning(app, MAIN_EDITOR_PENDING_WARNING)
        failed = True
    except Exception:
        failed = True

    def flush(name):
        callback = getattr(app, name, None)
        if callable(callback):
            callback()

    if attempt(flush, "_flush_pending_manual_override") and not manual_selection_pending(app):
        if flush_optional_proofreading_evidence(app):
            failed = True
    else:
        failed = True
    if app._last_pdic_write_changed:
        attempt(lambda: app._refresh_word_fill_check_from_line_count(
            app.current_index, len(app.entries), persist=True,
        ))
        attempt(lambda: app._update_page_row(app.current_index))
    return failed


def _publish_review_files(
    page, path, sidecar, old_pdic, old_sidecar, new_pdic, new_sidecar, changes,
) -> None:
    """Publish the planned bytes while ordinary publication owns the lock."""
    # Only conflicts DURING this write matter; there is no render-time pin.
    if (_bytes_or_absent(path) != old_pdic
            or _bytes_or_absent(sidecar) != old_sidecar):
        raise ReviewSaveSourceChanged("校对来源在准备写盘期间改变；未保存，请核对后重试")
    if _marker_present(_recovery_path(page)):
        raise RuntimeError("存在未完成的文件写入恢复标记")
    intent = None
    if len(changes) == 2:
        intent = _stage_recovery_intent(page, [
            ("pdic" if dest == path else "simplified", old, new)
            for dest, old, new in changes
        ])

    def check_journal():
        if intent is not None and not _recovery_marker_unchanged(*intent):
            raise OSError("校对恢复标记已变化；未确认保存")

    def clear_journal():
        if intent is not None:
            check_journal()
            intent[0].unlink()
            if _marker_present(intent[0]):
                raise OSError("校对恢复标记未能清除")

    attempted = []
    try:
        for dest, old, new in changes:
            check_journal()
            if _bytes_or_absent(dest) != old:
                raise ReviewSaveSourceChanged("校对来源在写盘期间改变；未保存，请核对后重试")
            # A publisher can raise after replacing the destination; mark it
            # attempted before calling it, but never roll back an unattempted
            # foreign sidecar revision.
            attempted.append((dest, old, new))
            _publish(dest, new)
            if _bytes_or_absent(dest) != new:
                raise OSError("校对文件写盘后读取不一致")
        # A later publication can overlap a foreign revision of the first
        # file, or of a companion that did not need writing. Confirm the pair
        # before changing live words or reporting success.
        if changes and (_bytes_or_absent(path) != new_pdic
                        or _bytes_or_absent(sidecar) != new_sidecar):
            raise ReviewSaveSourceChanged("校对文件在最终核对期间改变；请核对后重试")
        clear_journal()
    except BaseException as error:
        # Even a publisher that raises AFTER replacing a file must be
        # rolled back. Only restore exact bytes written by THIS attempt;
        # never overwrite a different third-party revision.
        rollback_ok = True
        for dest, old, new in reversed(attempted):
            try:
                check_journal()
                current = _bytes_or_absent(dest)
                if current == old:
                    continue
                if current == new:
                    _publish(dest, old)
                    if _bytes_or_absent(dest) != old:
                        rollback_ok = False
                else:
                    rollback_ok = False
            except Exception:
                rollback_ok = False
        if rollback_ok and intent is not None:
            try:
                clear_journal()
            except OSError:
                rollback_ok = False
        if not rollback_ok:
            if not isinstance(error, Exception):
                # Keep cancellation/exit semantics even if recovery fails.
                error.add_note("校对文件部分写入，请核对后重试保存")
                raise
            raise OSError("校对文件部分写入，请保留输入并核对恢复标记") from error
        raise


def _check_shared_edit(review, index, row, original, previous, stem):
    """A shared cache slot cannot identify which editor staged a correction."""
    shown = str(review.simplified_vars[index].get()).strip()
    flags = getattr(review, "simplified_manual_flags", ())
    values = getattr(review, "simplified_actual_values", ())
    manual = bool(flags[index]) if index < len(flags) else False
    actual = values[index] if index < len(values) else None
    staged = (manual and stem in review._simplified_dirty_pages
              and (not previous or not previous["manual"] or actual != previous["text"]))
    if staged or has_current_simplified_edit(review, row, original, shown, actual, manual):
        raise RuntimeError(
            f"坐标 ({row.x}, {row.y}) 对应多条记录，无法单独保存简体；"
            "请先复制简体修改并核对重复标记或副本，当前输入仍保留"
        )


def current_review_rows(review: Any):
    """Prove all ordinary review inputs still match the live page membership."""
    app = review.parent
    page = getattr(app, "current_page", None)
    if page is None or getattr(app, "project", None) is None:
        raise RuntimeError("当前没有可保存的校对页面")
    rows = tuple(review._bound_row_entries())
    originals = tuple(review.vars)
    simplified = tuple(review.simplified_vars)
    live = tuple(app.entries)
    if (getattr(review, "_rendered_page_stem", None) != page.stem
            or len(rows) != len(originals) or len(rows) != len(simplified)
            or len(rows) != len(live)
            or {id(row) for row in rows} != {id(row) for row in live}
            or len({id(row) for row in rows}) != len(rows)):
        raise RuntimeError("校对页面正在刷新；请在当前文字框显示完整后再保存")
    return rows


def direct_save_review(review: Any, *, delete_entry=None) -> bool:
    """Write visible current text, including ordinary single-row deletion."""
    rows = current_review_rows(review)
    if delete_entry is not None and not any(row is delete_entry for row in rows):
        raise RuntimeError("校对页面正在刷新；请在当前文字框显示完整后再保存")
    app = review.parent
    page = app.current_page
    originals = tuple(review.vars)
    live = tuple(app.entries)
    from .main_editor_sync import capture_review_main_editor_witness
    main_before = capture_review_main_editor_witness(app, rows)
    path = pdic_path(page)
    sidecar = simplified_review_path_for_image(page)
    marker = _recovery_path(page)
    if _marker_present(marker):
        raise RuntimeError("存在未完成的文件写入恢复标记")
    # Ordinary edits do not require historical authority. A separately queued
    # candidate choice, however, still owns its original page and source.
    old_pdic = _bytes_or_absent(path)
    if manual_selection_pending(app):
        from ..ui.review_selection_workflow import verify_pending_manual_source
        verify_pending_manual_source(app, page.stem)
        # If this save consumes a queued checkbox snapshot, honor its original
        # PDIC bytes just as the timer path does. Ordinary text saves do not
        # use any historical pin, nor does a manual-only publication retry.
        snapshot = app.__dict__.get("_deferred_save_snapshot")
        if snapshot is not None and (
            not isinstance(snapshot, tuple) or not snapshot or snapshot[0] != page
            or app.__dict__.get("_deferred_save_pdic_origin") != (page, old_pdic)
        ):
            raise RuntimeError("延迟校对的 PDIC 来源已改变或无法确认；人工输入仍保留")
    old_sidecar = _bytes_or_absent(sidecar)
    try:
        records, collisions = parse_records_with_collisions(old_sidecar)
    except (TypeError, ValueError, OverflowError):
        records, collisions = {}, {}
    counts = Counter(entry_key(row.x, row.y) for row in rows)
    shared = {key for key, count in counts.items() if count > 1} | collisions.keys()
    cached = getattr(review, "_simplified_page_cache", {}).get(page.stem, {})
    before_records = records.copy() if shared else None
    simplified_before = tuple(str(variable.get()) for variable in review.simplified_vars)
    chosen = []
    canonical_editors = []
    words = {}
    for index, (row, variable) in enumerate(zip(rows, originals)):
        original = str(variable.get()).strip()
        key = entry_key(row.x, row.y)
        word = canonical_pdic_word(original)
        words[id(row)] = word
        if word != original and row is not delete_entry:
            canonical_editors.append((variable, original, word))
        if key in shared:
            if row is not delete_entry:
                _check_shared_edit(review, index, row, original, records.get(key), page.stem)
            continue
        if row is delete_entry:
            records.pop(key, None)
            continue
        record = current_record(
            review, index, row, original, records.get(key), cached.get(key),
            persisted_original=word,
        )
        records[key] = record
        chosen.append((index, word, record))
    # The serializer reads Entry fields only. Copy only changed rows, and
    # leave all live model words untouched until publication succeeds.
    new_entries = [
        row if row.word == words[id(row)] else replace(row, word=words[id(row)])
        for row in live if row is not delete_entry
    ]
    from .main_ocr_choice_guard import verify_main_ocr_choice_publication
    verify_main_ocr_choice_publication(app, page, new_entries, old_pdic=old_pdic)
    new_pdic = native_text_bytes(serialize_pdic_text(new_entries, int(app.image.width), app.pages_tuple()))
    from .typed_word_save import note_typed_word, prepare_typed_words, finish_typed_words
    for row in live:
        if row is not delete_entry:
            note_typed_word(app, row, words[id(row)])
    typed_plan = prepare_typed_words(app, page, new_entries, new_pdic, old_pdic=old_pdic)
    new_sidecar = old_sidecar if records == before_records else native_text_bytes(
        serialize_records_text(page.stem, records, collisions=collisions)
    )
    changes = [
        (dest, old, new) for dest, old, new in (
            (path, old_pdic, new_pdic),
            (sidecar, old_sidecar, new_sidecar),
        ) if old != new
    ]
    if changes:
        with _review_publication_lock(page):
            _publish_review_files(page, path, sidecar, old_pdic, old_sidecar,
                                  new_pdic, new_sidecar, changes)

    elif (_bytes_or_absent(path) != old_pdic or _bytes_or_absent(sidecar) != old_sidecar):
        raise ReviewSaveSourceChanged("校对来源在准备写盘期间改变；未保存，请核对后重试")

    # Durable files first; optional UI/evidence state cannot veto success.
    for row in live:
        if row is not delete_entry:
            row.word = words[id(row)]
    if delete_entry is not None:
        app.entries[:] = [row for row in live if row is not delete_entry]
    if hasattr(review, "_review_render_original_words"):
        if delete_entry is not None:
            words.pop(id(delete_entry), None)
        review._review_render_original_words = words
    if hasattr(review, "_simplified_page_cache"):
        review._simplified_page_cache[page.stem] = records
    review._simplified_dirty_pages.discard(page.stem)
    app._last_pdic_write_changed = old_pdic != new_pdic
    queued = app.__dict__.get("_deferred_save_job")
    if queued is not None:
        try:
            app.after_cancel(queued)
        except (TclError, RuntimeError, AttributeError):
            pass
    for name in ("_deferred_save_job", "_deferred_save_snapshot", "_deferred_save_page"):
        app.__dict__[name] = None
    app.__dict__.pop("_deferred_save_pdic_origin", None)
    app.__dict__["_deferred_save_uncertain"] = False
    from .main_editor_sync import reconcile_main_editors_after_review
    notice = "校对保存成功：原词和简体均已按当前内容写入。"
    app._review_opencc_pending_page = page if any(
        not record["source_word"] and original for _, original, record in chosen
    ) else None
    if app._review_opencc_pending_page is not None:
        notice = "原词已保存；OpenCC不可用的词条暂用原词，之后可重新简体化。"
    reset_review_save_warnings(app, auxiliary_failed=False)
    auxiliary_failed = _finish_review_side_effects(
        review, chosen, [row for row in rows if row is not delete_entry],
        lambda parent, entries: reconcile_main_editors_after_review(parent, entries, main_before),
        canonical_editors=canonical_editors, simplified_before=simplified_before,
    )
    finish_typed_words(app, typed_plan)
    if auxiliary_failed:
        add_review_save_warning(app, AUXILIARY_WARNING)
    if shared:
        notice = "校对保存成功；重复坐标的简体记录保持原样，请核对重叠标记。"
    notice += review_save_warning_suffix(app)
    try:
        app.status_var.set(notice)
    except (TclError, RuntimeError):
        pass
    return True
