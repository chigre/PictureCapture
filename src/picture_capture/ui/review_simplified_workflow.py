"""Physical owner of simplified review callbacks.

ReviewWindow owns original public Tk signatures and passes current collaborators.
This module never imports app.py or changes the stored project formats.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..proofreading.direct_review_save import (
    apply_record, current_record, has_current_simplified_edit, matches_simplified_source,
)

if TYPE_CHECKING:
    import tkinter as tk
    from ..models import Entry as WordEntry


@dataclass(frozen=True)
class ReviewSimplifiedDeps:
    """Live collaborators resolved afresh by the GUI shell."""
    tk: object
    messagebox: object
    read_simplified_records: object
    simplified_review_path_for_image: object
    write_simplified_records: object
    simplified_entry_key: object
    simplify_text: object

def _bound_row_entries(self, deps: ReviewSimplifiedDeps) -> list[WordEntry]:
    """Return stable rendered-row bindings, with compatibility fallback."""
    bound = getattr(self, "row_entries", None)
    return list(bound) if bound is not None else self.parent._ordered_entries_reading_order()


def discard_clean_simplified_pages(self) -> None:
    """Release saved sidecars when leaving a page; never discard dirty edits."""
    cache = getattr(self, "_simplified_page_cache", None)
    if cache is None:
        return
    dirty = getattr(self, "_simplified_dirty_pages", ())
    for stem in tuple(cache):
        if stem not in dirty:
            cache.pop(stem, None)


def _simplified_page_records(self, deps: ReviewSimplifiedDeps, page_stem: str | None = None) -> dict[str, dict]:
    read_simplified_records = deps.read_simplified_records
    simplified_review_path_for_image = deps.simplified_review_path_for_image
    stem = str(page_stem or (self.parent.current_page.stem if self.parent.current_page else ""))
    if not stem:
        return {}
    if stem not in self._simplified_page_cache:
        page = None
        if self.parent.project:
            for candidate in self.parent.project.images:
                if candidate.stem == stem:
                    page = candidate
                    break
        if page is None and self.parent.current_page and self.parent.current_page.stem == stem:
            page = self.parent.current_page
        if page is None:
            return {}
        path = simplified_review_path_for_image(page)
        try:
            records = read_simplified_records(path)
        except (TypeError, ValueError, OverflowError):
            records = {}
        self._simplified_page_cache[stem] = records
    return self._simplified_page_cache[stem]


def _simplified_display_from_value(deps: ReviewSimplifiedDeps, original: str, value: str | None, manual: bool) -> str:
    if value is None:
        return "OpenCC不可用"
    if not manual and value == original:
        return "√"
    return value


def _auto_simplified_value(self, deps: ReviewSimplifiedDeps, original: str, fallback: str | None = None) -> str | None:
    simplify_text = deps.simplify_text
    converted = simplify_text(original)
    if converted is None:
        return fallback
    return converted


def _capture_simplified_edits(self, deps: ReviewSimplifiedDeps, page_stem: str | None = None) -> None:
    stem = str(page_stem or "")
    if (not stem or not getattr(self, "simplified_vars", [])
            or self.__dict__.get("_r3_simplified_capture_blocked", False)):
        return
    rows = _owned_rendered_simplified_rows(self)
    if rows is None or self.parent.current_page.stem != stem:
        return
    capture_bound_simplified_rows(self, stem, rows, deps.simplified_entry_key)


def capture_bound_simplified_rows(self, stem, rows, entry_key):
    """Stage the latest text for rows already proved by the repaint owner."""
    records = self._simplified_page_records(stem)
    for i, row in enumerate(rows):
        key = entry_key(row.x, row.y)
        original = self.vars[i].get().strip()
        former = records.get(key)
        record = current_record(self, i, row, original, former, former)
        if record != former:
            records[key] = record
            self._simplified_dirty_pages.add(stem)
        apply_record(self, i, original, record)


def _disk_collision_keys(page, deps):
    from ..proofreading.simplified_review import parse_records_with_collisions
    from ..proofreading.transactions import _bytes_or_absent
    path = deps.simplified_review_path_for_image(page)
    return parse_records_with_collisions(_bytes_or_absent(path))[1].keys()


def _persist_simplified_page(self, deps: ReviewSimplifiedDeps, page_stem: str | None = None) -> None:
    stem = str(page_stem or (self.parent.current_page.stem if self.parent.current_page else ""))
    if not stem or not self.parent.project:
        return
    page = self.parent.current_page
    if page is None or page.stem != stem or self._rendered_page_stem != stem:
        raise RuntimeError("不是当前校对页面")
    from ..proofreading.transactions import _marker_present, _recovery_path
    if _marker_present(_recovery_path(page)):
        raise RuntimeError("存在未完成的文件写入恢复标记")
    path = deps.simplified_review_path_for_image(page)
    records = self._simplified_page_records(stem)
    if _disk_collision_keys(page, deps):
        raise RuntimeError("简体副本含重复坐标，请通过校对保存保留原记录。")
    deps.write_simplified_records(path, stem, records)
    self._simplified_dirty_pages.discard(stem)


def _simplified_query_for_index(self, deps: ReviewSimplifiedDeps, index: int) -> str:
    if not (0 <= index < len(self.vars)):
        return ""
    if index < len(self.simplified_actual_values):
        value = self.simplified_actual_values[index]
        if value is not None and str(value).strip():
            return str(value).strip()
    shown = self.simplified_vars[index].get().strip() if index < len(self.simplified_vars) else ""
    if shown == "√":
        return self.vars[index].get().strip()
    if shown and shown != "OpenCC不可用":
        return shown
    return ""


def lookup_simplified_online(self, deps: ReviewSimplifiedDeps, index: int) -> None:
    if not (0 <= index < len(self.vars)):
        return
    self.set_active(index)
    word = self._simplified_query_for_index(index)
    if not word:
        self.network_lookup_status_var.set("网络词汇核验：简化词条为空")
        return
    self._schedule_network_lookup(word, force=True)


def _focus_simplified_editor(self, deps: ReviewSimplifiedDeps, index: int) -> None:
    tk = deps.tk
    self.set_active(index)
    if not (0 <= index < len(self.simplified_editors)):
        return
    # Auto placeholders are scan-friendly but awkward to type over. Select
    # them on focus so the first keystroke replaces √/OpenCC提示 directly.
    if self.simplified_vars[index].get() in {"√", "OpenCC不可用"}:
        try:
            self.simplified_editors[index].selection_range(0, "end")
        except tk.TclError:
            pass


def _owned_rendered_simplified_rows(self, *, live_entries=None):
    """Prove every Tk row still belongs to the live page and original pixels.

    The current reading/SECTION order is not an owner of old Tk row indices.
    Refuse partial redraws, cross-page callbacks and duplicated XY keys rather
    than attaching a human edit to another Entry's sidecar record.
    """
    page = getattr(self.parent, "current_page", None)
    bound = getattr(self, "row_entries", None)
    if (page is None or bound is None
            or getattr(self, "_rendered_page_stem", "") != page.stem
            or getattr(self, "_filter_rows_active", False)):
        return None
    rows = tuple(bound)
    live = tuple(getattr(self.parent, "entries", ()) if live_entries is None else live_entries)
    if (not rows or len(rows) != len(live)
            or len(rows) != len(getattr(self, "vars", ()))
            or len(rows) != len(getattr(self, "simplified_vars", ()))
            or len(rows) != len(getattr(self, "simplified_manual_flags", ()))
            or len(rows) != len(getattr(self, "simplified_actual_values", ()))):
        return None
    if ({id(row) for row in rows} != {id(row) for row in live}
            or len({id(row) for row in rows}) != len(rows)):
        return None
    try:
        coordinates = [(int(row.x), int(row.y)) for row in rows]
    except (TypeError, ValueError, AttributeError):
        return None
    if len(set(coordinates)) != len(rows):
        return None
    return rows


def _claim_simplified_clipboard_edit(self, deps: ReviewSimplifiedDeps, index: int) -> str | None:
    rows = _owned_rendered_simplified_rows(self)
    if rows is None or not 0 <= index < len(rows):
        return "break"
    owned = rows[index]
    page_stem = self.parent.current_page.stem
    if not self.parent._claim_page_for_manual_edit():
        return "break"

    def apply_if_still_owned():
        fresh = _owned_rendered_simplified_rows(self)
        if (fresh is not None and 0 <= index < len(fresh)
                and fresh[index] is owned and self.parent.current_page.stem == page_stem):
            self.on_simplified_key(type("_Event", (), {})(), index)

    self.after_idle(apply_if_still_owned)
    return None


def on_simplified_key(self, deps: ReviewSimplifiedDeps, _event: tk.Event, index: int) -> None:
    rows = _owned_rendered_simplified_rows(self)
    if rows is None or not 0 <= index < len(rows):
        return
    widget = getattr(_event, "widget", None)
    editors = getattr(self, "simplified_editors", ())
    if widget is not None and (index >= len(editors) or editors[index] is not widget):
        return
    entry = rows[index]
    value = self.simplified_vars[index].get().strip()
    original = self.vars[index].get().strip()
    actual = self.simplified_actual_values[index]
    manual = self.simplified_manual_flags[index]
    if not has_current_simplified_edit(self, entry, original, value, actual, manual):
        return
    if not self.parent._claim_page_for_manual_edit():
        return
    fresh = _owned_rendered_simplified_rows(self)
    if (fresh is None or index >= len(fresh) or fresh[index] is not entry
            or self.vars[index].get().strip() != original
            or self.simplified_vars[index].get().strip() != value):
        return
    stem = self._rendered_page_stem
    text = original if value == "√" else value
    self._simplified_page_records(stem)[deps.simplified_entry_key(entry.x, entry.y)] = {
        "x": int(entry.x), "y": int(entry.y), "source_word": original,
        "text": text, "manual": True,
    }
    self.simplified_actual_values[index] = text
    self.simplified_manual_flags[index] = True
    self._simplified_dirty_pages.add(stem)
    if index == self.active_index:
        self._refresh_cc_simplified_comparison(index)


def _refresh_simplified_for_index(self, deps: ReviewSimplifiedDeps, index: int) -> None:
    rows = _owned_rendered_simplified_rows(self)
    if rows is None or not 0 <= index < len(rows):
        return
    stem = self._rendered_page_stem
    _refresh_owned_simplified_row(
        self, deps, index, rows[index], stem, self._simplified_page_records(stem),
    )


def _refresh_owned_simplified_row(self, deps, index, row, stem, records) -> None:
    """Refresh a row already validated by the synchronous caller."""
    original = self.vars[index].get().strip()
    key = deps.simplified_entry_key(row.x, row.y)
    former = records.get(key)
    # A stale source requests conversion, but a paste/IME edit that has not
    # dispatched its key callback still belongs to the current editor.
    if not matches_simplified_source(former, original, str(row.word)):
        record = current_record(self, index, row, original, former, former)
        records[key] = record
        apply_record(self, index, original, record)
        self._simplified_dirty_pages.add(stem)
    if index == getattr(self, "active_index", -1):
        self._refresh_cc_simplified_comparison(index)


def _refresh_all_simplified(self, deps: ReviewSimplifiedDeps) -> None:
    rows = _owned_rendered_simplified_rows(self)
    if rows is None:
        return
    stem = self._rendered_page_stem
    records = self._simplified_page_records(stem)
    for index, row in enumerate(rows):
        _refresh_owned_simplified_row(self, deps, index, row, stem, records)



def regenerate_simplified_current_page(self, deps: ReviewSimplifiedDeps) -> None:
    """Regenerate visible words without historical-source restrictions."""
    rows = _owned_rendered_simplified_rows(self)
    if rows is None:
        return
    originals = [var.get().strip() for var in self.vars]
    regenerated = [deps.simplify_text(word) for word in originals]
    if any(value is None for value in regenerated):
        deps.messagebox.showerror("重新简体化", "OpenCC不可用，原词仍可正常保存。", parent=self)
        return
    if not self.parent._claim_page_for_manual_edit():
        return
    fresh = _owned_rendered_simplified_rows(self)
    if (fresh is None or len(fresh) != len(rows)
            or any(a is not b for a, b in zip(rows, fresh))
            or [var.get().strip() for var in self.vars] != originals):
        return
    stem = self._rendered_page_stem
    # Regeneration may be used as a pure preview by lightweight clients.
    collisions = set()
    if getattr(deps, "simplified_review_path_for_image", None):
        try:
            collisions = _disk_collision_keys(self.parent.current_page, deps)
        except OSError:
            self.parent.status_var.set("简体副本读取失败，已保留当前输入，请检查文件。")
            return
    records = self._simplified_page_records(stem)
    updated = 0
    for i, (row, word, value) in enumerate(zip(rows, originals, regenerated)):
        if deps.simplified_entry_key(row.x, row.y) in collisions:
            continue
        self._simplified_dirty_pages.add(stem)
        updated += 1
        record = {"x": int(row.x), "y": int(row.y), "source_word": word,
                  "text": str(value), "manual": False}
        records[deps.simplified_entry_key(row.x, row.y)] = record
        apply_record(self, i, word, record)
    self._refresh_cc_simplified_comparison(self.active_index)
    if collisions:
        self.parent.status_var.set(
            f"重复坐标的简体记录保持原样；其余 {updated} 条已预览，请使用校对保存。"
        )
        return
    if any(str(row.word) != word for row, word in zip(rows, originals)):
        self.parent.status_var.set(f"已重新简体化 {len(rows)} 条，请保存当前原词及简体。")
        return
    # An explicit regenerate on an unchanged original is a direct write.
    # A real I/O failure leaves the current regenerated text dirty for retry.
    try:
        self._persist_simplified_page(stem)
    except (OSError, RuntimeError, ValueError):
        self.parent.status_var.set("重新简体化结果尚未写入，请直接重试保存。")
        return
    self.parent.status_var.set(f"已重新简体化当前页：{len(rows)} 条")



def _apply_simplified_visibility(self, deps: ReviewSimplifiedDeps) -> None:
    tk = deps.tk
    show = bool(self.review_show_simplified_var.get())
    # No Tk event-loop dispatch occurs in this synchronous layout pass.
    # Validate the complete rendered page once, not once for every widget.
    rows = _owned_rendered_simplified_rows(self) if show else None
    stem = self._rendered_page_stem if rows is not None else None
    records = self._simplified_page_records(stem) if rows is not None else None
    for index, (frame, widget) in enumerate(zip(self.editor_frames, self.simplified_editors)):
        button = self.simplified_search_buttons[index] if index < len(self.simplified_search_buttons) else None
        try:
            if show:
                if rows is not None and index < len(rows):
                    _refresh_owned_simplified_row(self, deps, index, rows[index], stem, records)
                frame.columnconfigure(1, weight=1, uniform=f"review_pair_{index}")
                frame.columnconfigure(2, weight=1, uniform=f"review_pair_{index}")
                widget.grid()
                if button is not None:
                    button.grid()
            else:
                widget.grid_remove()
                if button is not None:
                    button.grid_remove()
                frame.columnconfigure(1, weight=1, uniform="")
                frame.columnconfigure(2, weight=0, uniform="")
        except tk.TclError:
            pass


def _toggle_review_simplified(self, deps: ReviewSimplifiedDeps) -> None:
    self.parent.settings.review_show_simplified = bool(self.review_show_simplified_var.get())
    self.parent.save_settings()
    self._apply_simplified_visibility()

