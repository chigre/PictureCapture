"""Ordinary ReviewWindow saves use current editor text, not historical authority.

The sidecar's source_word is only an OpenCC refresh hint. Actual file writes
remain atomic per file; the existing short-lived recovery journal handles an
interrupted two-file write. No history snapshot or historical-source lease
authorizes an ordinary Save/Next.
"""
from __future__ import annotations

from dataclasses import replace
from tkinter import TclError
from typing import Any

from ..io.formats import native_text_bytes, pdic_path, serialize_pdic_text
from ..persistence.project_storage import simplified_review_path_for_image
from .simplified_review import read_records, serialize_records_text
from .transactions import (
    _bytes_or_absent, _marker_present, _publish, _recovery_path,
    _rollback_failed_publish, _stage_recovery,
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


def current_record(review, index: int, row, original: str, previous, staged) -> dict:
    """Prefer newly entered simplified text; otherwise refresh changed words."""
    shown = str(review.simplified_vars[index].get()).strip()
    flags = getattr(review, "simplified_manual_flags", ())
    values = getattr(review, "simplified_actual_values", ())
    manual = bool(flags[index]) if index < len(flags) else False
    actual = values[index] if index < len(values) else None
    expected = {
        str(review._simplified_display_from_value(word, actual, manual)).strip()
        for word in (str(row.word).strip(), original)
    }
    text = original if shown == "√" else shown
    # A paste/IME change can reach Save without any key callback.
    if shown not in expected:
        return {"x": int(row.x), "y": int(row.y), "source_word": original,
                "text": text, "manual": True}
    # A conversion/manual edit already staged for this exact live original
    # needs no second OpenCC call.
    if (isinstance(staged, dict) and staged.get("source_word") == original
            and staged.get("text") == text and bool(staged.get("manual")) == manual):
        return dict(staged)
    if (original != str(row.word) or previous is None
            or previous.get("source_word") != original):
        return automatic_record(review, row, original)
    return {"x": int(row.x), "y": int(row.y), "source_word": original,
            "text": original if actual is None else text, "manual": manual}


def apply_record(review, index: int, original: str, record: dict) -> None:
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
    display = review._simplified_display_from_value(original, actual, manual)
    variable = review.simplified_vars[index]
    if str(variable.get()) != str(display):
        variable.set(display)


def direct_save_review(review: Any, *, delete_entry=None) -> bool:
    """Write visible current text, including ordinary single-row deletion."""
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
            or len({id(row) for row in rows}) != len(rows)
            or (delete_entry is not None and not any(row is delete_entry for row in rows))):
        raise RuntimeError("校对页面正在刷新；请在当前文字框显示完整后再保存")
    path = pdic_path(page)
    sidecar = simplified_review_path_for_image(page)
    marker = _recovery_path(page)
    if _marker_present(marker):
        raise RuntimeError("存在未完成的文件写入恢复标记")
    # Only current bytes needed for this write; never require a render-time
    # pin, matching historical source_word, or an OCR/history fingerprint.
    old_pdic = _bytes_or_absent(path)
    old_sidecar = _bytes_or_absent(sidecar)
    records = read_records(sidecar)
    cached = getattr(review, "_simplified_page_cache", {}).get(page.stem, {})
    chosen = []
    words = {}
    for index, (row, variable) in enumerate(zip(rows, originals)):
        original = str(variable.get()).strip()
        key = f"{int(row.x)},{int(row.y)}"
        words[id(row)] = original
        if row is delete_entry:
            records.pop(key, None)
            continue
        record = current_record(review, index, row, original, records.get(key), cached.get(key))
        records[key] = record
        chosen.append((index, original, record))
    new_entries = [replace(row, word=words[id(row)]) for row in live if row is not delete_entry]
    new_pdic = native_text_bytes(serialize_pdic_text(new_entries, int(app.image.width), app.pages_tuple()))
    new_sidecar = native_text_bytes(serialize_records_text(page.stem, records))
    changes = [
        (role, old, new) for role, old, new in (
            ("pdic", old_pdic, new_pdic), ("simplified", old_sidecar, new_sidecar),
        ) if old != new
    ]
    destinations = {"pdic": path, "simplified": sidecar}
    if changes:
        # This is a transient write-recovery record, not a historical
        # snapshot. It exists only while the actual files are being written.
        if (_bytes_or_absent(path) != old_pdic or _bytes_or_absent(sidecar) != old_sidecar):
            raise OSError("校对文件在本次写入准备期间发生变化，请重试")
        marker = _stage_recovery(page, changes, rollback_required=True)
        try:
            for role, old, new in changes:
                target = destinations[role]
                if _bytes_or_absent(target) != old:
                    raise OSError("校对文件在本次写入期间发生变化，请重试")
                _publish(target, new)
            if (_bytes_or_absent(path) != new_pdic or _bytes_or_absent(sidecar) != new_sidecar):
                raise OSError("校对文件写盘后读取不一致")
            marker.unlink()
        except Exception:
            try:
                if _marker_present(marker):
                    _rollback_failed_publish(page)
            except (OSError, RuntimeError, ValueError):
                pass
            raise

    # Durable files first; optional UI/evidence state cannot veto success.
    for row in live:
        if row is not delete_entry:
            row.word = words[id(row)]
    if delete_entry is not None:
        app.entries[:] = [row for row in live if row is not delete_entry]
    if hasattr(review, "_simplified_page_cache"):
        review._simplified_page_cache[page.stem] = records
    # Retained solely as a compatibility hint for independent candidate/
    # replay operations. Ordinary saves do not read or validate this pin.
    if hasattr(review, "_r3_simplified_source_bytes"):
        review._r3_simplified_source_bytes[page.stem] = (sidecar.resolve(), new_sidecar)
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
    if any(not record["source_word"] and original for _, original, record in chosen):
        notice = "原词已保存；OpenCC不可用的词条暂用原词，之后可重新简体化。"
    try:
        for index, original, record in chosen:
            apply_record(review, index, original, record)
        reconcile_main_editors_after_review(app, [row for row in rows if row is not delete_entry])
        for name in ("_flush_pending_manual_override", "_flush_proofreading_candidate_evidence",
                     "_flush_proofreading_add_evidence"):
            callback = getattr(app, name, None)
            if callable(callback):
                callback()
        if app._last_pdic_write_changed:
            app._refresh_word_fill_check_from_line_count(app.current_index, len(app.entries), persist=True)
            app._update_page_row(app.current_index)
    except Exception:
        notice += " 附属界面或状态未刷新。"
    try:
        app.status_var.set(notice)
    except (TclError, RuntimeError):
        pass
    return True
