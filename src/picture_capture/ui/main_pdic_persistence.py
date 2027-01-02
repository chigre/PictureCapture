"""Main Tk page PDIC save, editor snapshot and autosave lifecycle.

Keeps original transaction quarantine, deferred snapshot and batch page ownership
invariants. The public app methods inject patched IO/Tk collaborators at call time.
"""
from __future__ import annotations
from .section_draft import retry_sections
from typing import Any, TYPE_CHECKING
from pathlib import Path

from .review_page_sync import focused_review_save_pending
from ..proofreading.save_notices import (
    ReviewEditorTextConflict, ReviewSaveSourceChanged, flush_optional_proofreading_evidence,
    manual_selection_pending, refresh_saved_page_status,
    review_save_warning_suffix,
)

if TYPE_CHECKING:
    from ..models import Entry as WordEntry
    import tkinter as tk

def _ordered_entries_reading_order(self, *, deps: dict[str, Any]) -> list[WordEntry]:
    """Return entries in reading order without mutation."""
    sort_entries_reading_order = deps["sort_entries_reading_order"]
    image = self.__dict__.get("image")
    entries = list(self.__dict__.get("entries") or [])
    settings = self.__dict__.get("settings")
    if image is None or settings is None or not entries:
        return entries
    return sort_entries_reading_order(
        entries, self._get_cached_display_geometry(), self.page_sections,
    )

def _sort_entries_reading_order(self, *, deps: dict[str, Any]) -> None:
    """Keep manual and OCR entries in one geometry-based reading order."""
    entries = self.__dict__.get("entries")
    if entries is None:
        return
    entries[:] = self._ordered_entries_reading_order()

def pages_tuple(self, index: int | None = None, *, deps: dict[str, Any]) -> tuple[str, str, str]:
    assert self.project
    i = self.current_index if index is None else index
    current = self.project.images[i].stem
    previous = self.project.images[i - 1].stem if i > 0 else "@"
    following = self.project.images[i + 1].stem if i + 1 < len(self.project.images) else "@"
    return current, previous, following

def save_pdic(self, silent: bool = False, sync_editors: bool = True, *, deps: dict[str, Any]) -> None:
    tk = deps["tk"]
    pdic_path = deps["pdic_path"]
    write_pdic = deps["write_pdic"]
    if not self.project or not self.current_page or self.image is None: return
    if self.__dict__.get("_batch_reload_required_page") == self.current_page:
        raise RuntimeError("批量结果未确认，拒绝用旧页面覆盖 PDIC；请重新加载")
    if self.__dict__.get("_batch_active", False) and not self._can_save_current_during_batch_navigation():
        return
    from ..proofreading.transactions import _recovery_path, _marker_present
    if _marker_present(_recovery_path(self.current_page)):
        raise RuntimeError("Unresolved R3 transaction; refusing PDIC save")
    # Ordinary ReviewWindow is the current text owner. Dispatch before
    # legacy deferred/candidate source checks; the direct writer handles
    # its own current files and any actual incomplete write marker.
    if sync_editors:
        review = getattr(self, "review_window", None)
        if review is not None and review.winfo_exists():
            if focused_review_save_pending(review):
                raise RuntimeError("筛选校对尚有未确认修改；请完成或核对筛选保存后再保存主界面")
            if (
                not getattr(review, "_filter_rows_active", False)
                and (
                    getattr(review, "_rendered_page_stem", None) == self.current_page.stem
                    or getattr(review, "vars", ())
                    or getattr(review, "simplified_vars", ())
                )
            ):
                if review.save(redraw_main=False) is False:
                    raise RuntimeError("校对窗口拒绝保存，主界面文字仍保留；请核对后重试")
                return
    if self.__dict__.get("_deferred_save_uncertain", False):
        raise RuntimeError("R3 PDIC write outcome uncertain; reload/recover before saving")
    # A queued checkbox's manual source and original PDIC must be intact
    # before any regular save can consume the same in-memory edits.
    from .review_selection_workflow import verify_pending_manual_source
    from ..proofreading.transactions import _bytes_or_absent
    verify_pending_manual_source(self, self.current_page.stem)
    pending = self.__dict__.get("_deferred_save_snapshot")
    pin = self.__dict__.get("_deferred_save_pdic_origin")
    if pending is not None and pin is not None:
        if (
            not isinstance(pin, tuple) or len(pin) != 2
            or pin[0] != self.current_page
            or _bytes_or_absent(pdic_path(self.current_page)) != pin[1]
        ):
            raise RuntimeError("R3 当前 PDIC 已被其他人修改，拒绝覆盖延迟校对")
    # Commit live state; cancel any older queued checkbox snapshot.
    deferred_job = self.__dict__.get("_deferred_save_job")
    if deferred_job is not None:
        try:
            self.after_cancel(deferred_job)
        except tk.TclError:
            pass
    self.__dict__["_deferred_save_job"] = None
    # Keep the queued snapshot until the actual PDIC publication succeeds.
    from ..proofreading.save_safety import protect_app_pdic_commit
    with protect_app_pdic_commit(self):
        # Review edits bypass stale main-canvas editor values.
        if sync_editors:
            self._sync_entry_editor_texts()
        self._sort_entries_reading_order()
        from ..proofreading.main_ocr_choice_guard import verify_main_ocr_choice_publication
        verify_main_ocr_choice_publication(self, self.current_page, self.entries)
        from ..proofreading.typed_word_save import prepare_typed_words, finish_typed_words
        typed_plan = prepare_typed_words(self, self.current_page, self.entries)
        changed = write_pdic(pdic_path(self.current_page), self.entries, self.image.width, self.pages_tuple())
    self.__dict__["_deferred_save_snapshot"] = None
    self.__dict__["_deferred_save_page"] = None
    self.__dict__["_deferred_save_uncertain"] = False
    self.__dict__.pop("_deferred_save_pdic_origin", None)
    self._last_pdic_write_changed = changed
    try:
        self._flush_pending_manual_override()
    except Exception:
        # PDIC has already committed; do not permit another stale PDIC
        # publication while this human sidecar is unverified.
        self.__dict__["_deferred_save_uncertain"] = True
        raise
    finish_typed_words(self, typed_plan)
    flush_optional_proofreading_evidence(self)
    if changed:
        refresh_saved_page_status(self, self.current_index, line_count=len(self.entries))
    if not silent:
        notice = f"已保存 {pdic_path(self.current_page).name}" if changed else "内容无变化，无需保存"
        self.status_var.set(notice + review_save_warning_suffix(self))

def _sync_entry_editor_texts(self, *, deps: dict[str, Any]) -> None:
    """Stage every active editor before changing any Entry object."""
    tk = deps["tk"]
    from ..proofreading.main_editor_sync import _editor_destroyed

    active_ids = {id(entry) for entry in self.entries}
    staged = {}
    for editor, entry in tuple(self.entry_editor_bindings):
        if id(entry) not in active_ids or _editor_destroyed(editor):
            continue
        try:
            text = editor.get().strip()
        except (tk.TclError, RuntimeError, ValueError) as exc:
            if _editor_destroyed(editor):
                continue
            raise RuntimeError("主界面编辑框暂不可读取；文字仍保留，请重试保存") from exc
        if text == entry.word:
            continue
        previous = staged.get(id(entry))
        if previous is not None and previous[1] != text:
            raise RuntimeError("主界面同一词条存在不同人工输入；文字仍保留，请核对后保存")
        staged[id(entry)] = (entry, text)
    from ..proofreading.typed_word_save import note_typed_word
    for entry, text in staged.values():
        note_typed_word(self, entry, text)
        entry.word = text

def toggle_autosave(self, *, deps: dict[str, Any]) -> None:
    if self.autosave_job:
        self.after_cancel(self.autosave_job)
        self.autosave_job = None
    if self.autosave_var.get():
        delay = max(1, round(self.settings.batch_interval * 1000))
        self.autosave_job = self.after(delay, self.autosave_tick)

def autosave_tick(self, *, deps: dict[str, Any]) -> None:
    tk = deps["tk"]
    self.autosave_job = None
    if not self.autosave_var.get():
        return
    stage = "page"
    try:
        # Autosave PDIC only for editable batch pages; never autosave PPP
        # while a background batch owns the current page.
        if self._batch_active and not self._can_save_current_during_batch_navigation():
            return
        if self.project and self.current_page:
            self._last_pdic_write_changed = False
            review = self.review_window
            review_saved = False
            if review is not None:
                stage = "review"
                if review.winfo_exists():
                    review_saved = bool(review.autosave_commit())
                else:
                    self.review_window = None
            if not review_saved:
                stage = "pdic"
                self.save_pdic(silent=True)
            stage = "ppp"
            # A background save must never reload the older disk polygons
            # on a write error or open a modal. Use the existing strict
            # persistence boundary and retain the live edits for retry.
            polygon_changed = False if self._batch_active else self._save_normalized_ppp(strict=True)
            if self._last_pdic_write_changed or polygon_changed:
                # PPP saving does not prove the human PDIC was published.
                # The filtered callback can still be in flight or uncertain
                # even when a separate polygon save succeeded.
                if focused_review_save_pending(review):
                    self.status_var.set(
                        "其他页面内容已自动保存，但筛选校对文字未保存或未确认；"
                        "输入仍保留，请核对筛选保存后重试。"
                    )
                elif (
                    review is not None
                    and not getattr(review, "_filter_rows_active", False)
                    and getattr(review, "_r3_autosave_unconfirmed", False)
                ):
                    # A successful PPP polygon save does not prove that
                    # a stale ordinary ReviewWindow text row was committed.
                    if manual_selection_pending(self):
                        self.status_var.set("人工选择记录未确认；请核对后重试，不要切页。")
                    else:
                        self.status_var.set(
                            "其他页面内容已自动保存，但校对文字未保存或未确认；"
                            "输入仍保留，请核对校对页面后重试。"
                        )
                elif getattr(self, "_review_opencc_pending_page", None) == self.current_page:
                    self.status_var.set("原词已保存；OpenCC不可用的词条暂用原词，之后可重新简体化。" + review_save_warning_suffix(self))
                else:
                    self.status_var.set("已自动保存" + review_save_warning_suffix(self))
    except (OSError, RuntimeError, ValueError, tk.TclError) as error:
        # In particular, never fall back to stale main-canvas buffers when
        # ReviewWindow's PDIC transaction failed.
        if stage == "ppp":
            review = self.review_window
            pending = focused_review_save_pending(review) or bool(
                getattr(review, "_r3_autosave_unconfirmed", False)
            )
            text_state = "校对文字尚未确认；" if pending else "文字保存步骤已完成；"
            self.status_var.set(
                f"{text_state}插图自动保存失败或未完成；未确认的插图编辑仍保留，请检查 PPP 后重试。"
            )
        elif stage == "review" and isinstance(
            error, (ReviewSaveSourceChanged, ReviewEditorTextConflict, UnicodeError),
        ):
            from .review_page_lifecycle import _safe_review_save_failure
            self.status_var.set(
                f"校对文字自动保存未完成：{_safe_review_save_failure(error)}；"
                "两边的文字仍保留，未执行后续插图保存。"
            )
        else:
            owner = "校对文字" if stage == "review" else "当前页文字"
            self.status_var.set(
                f"{owner}自动保存失败或未完成；文字仍保留在编辑框中，未执行后续插图保存，请核对编辑框与文件权限后重试。"
            )
    finally:
        # Failed I/O must not silently disable the next autosave tick.
        self.toggle_autosave()


# Page navigation and SECTION durability, without changing PDIC/PPP formats.

def _save_current_page_files(self, *, sync_editors: bool = True, deps: dict[str, Any]) -> tuple[Path, Path] | None:
    pdic_path = deps["pdic_path"]
    """Persist all editable artifacts for the currently displayed page.

    Page navigation must commit both the visible headword editors (.pdic)
    and illustration polygons (.ppp) before another page replaces them.
    """
    if not self.project or not self.current_page or self.image is None:
        return None
    if getattr(self, "_batch_active", False):
        raise RuntimeError("批量任务运行中，暂不能保存全部页面文件")
    retry_sections(self)
    self.save_pdic(silent=True, sync_editors=sync_editors)
    ppp = self._ppp_write_path(self.current_page)
    self._save_normalized_ppp(strict=True)
    refresh_saved_page_status(self, self.current_index)
    return pdic_path(self.current_page), ppp

def _save_current_page_by_mode(self, *, sync_editors: bool = True, deps: dict[str, Any]) -> Path | None:
    pdic_path = deps["pdic_path"]
    """ save current page by mode."""
    if not self.project or not self.current_page or self.image is None:
        return None
    if self.__dict__.get("_batch_active", False) and not self._can_save_current_during_batch_navigation():
        self.status_var.set("后台任务运行中：当前页只读，避免覆盖处理结果。")
        return None
    retry_sections(self)
    from .controllers.illustration import retry_pending_ppp
    retry_pending_ppp(self)
    from ..illustration.profile import effective_page_kind
    if effective_page_kind(self.settings, self.current_page) == "illustrated":
        return None
    if self.polygon_draw_var.get() and not getattr(self, "_batch_allow_pdic_edits", False):
        target = self._ppp_write_path(self.current_page)
        self._save_normalized_ppp(strict=True)
        refresh_saved_page_status(self, self.current_index)
        return target
    self.save_pdic(silent=True, sync_editors=sync_editors)
    return pdic_path(self.current_page)

def save_current_page(self, *, deps: dict[str, Any]) -> None:
    if not self.guard():
        return
    try:
        saved = self._save_current_page_by_mode()
        if saved is not None:
            mode = "插图" if self.polygon_draw_var.get() else "画线"
            notice = f"已保存当前页（{mode}）：{saved.name}"
            pending = getattr(self, "_review_opencc_pending_page", None)
            if pending is not None and pending == self.current_page:
                notice += "；部分简体因OpenCC不可用暂未更新。"
            self.status_var.set(notice + review_save_warning_suffix(self))
    except Exception as exc:
        self.show_error("保存当前页失败", exc)

def _persist_current_page_sections(self, *, deps: dict[str, Any]) -> None:
    LayoutTransform = deps["LayoutTransform"]
    write_page_sections = deps["write_page_sections"]
    """Save explicit SECTION bounds without touching PDIC/PPP."""
    if self.current_page is None or self.image is None:
        return
    transform = LayoutTransform(
        str(getattr(self.settings, "layout_transform", "identity") or "identity")
    )
    canonical_width, canonical_height = transform.canonical_size(self.image.size)
    write_page_sections(
        self.current_page,
        list(self.page_sections),
        canonical_width=canonical_width,
        canonical_height=canonical_height,
        layout_transform=transform.kind,
        retry=vars(self).get("_section_publish_retry"),
    )


def save_all(self) -> None:
    """Guard once, then commit PDIC before PPP; do not hide I/O failures."""
    if not self.guard():
        return
    retry_sections(self)
    self.save_pdic()
    if getattr(self, "_batch_active", False):
        self.status_var.set("文字保存步骤已完成；批量任务运行中，暂不保存 PPP。"
                            + review_save_warning_suffix(self))
        return
    self._save_normalized_ppp(strict=True)


def save_settings(self, *, deps: dict[str, Any]) -> None:
    """Keep project-only user settings persistence and historical status."""
    settings_path = deps["settings_path"]
    if self.project:
        self.settings.to_json(settings_path(self.project.root))
        self.status_var.set("参数已保存")


def order_key(self, word: str, *, key_func, latin_order) -> tuple:
    """Read the live sorting policy without changing collator or state."""
    return key_func(
        word,
        getattr(self.settings, "headword_sort_mode", "auto"),
        getattr(self.settings, "ocr_language", "eng"),
        getattr(self.settings, "headword_custom_order", latin_order),
        getattr(self.settings, "headword_custom_fold_accents", True),
    )


def order_display_key(self, word: str, *, key_func, latin_order) -> str:
    """Display-side collation uses precisely the same setting fallback order."""
    return key_func(
        word,
        getattr(self.settings, "headword_sort_mode", "auto"),
        getattr(self.settings, "ocr_language", "eng"),
        getattr(self.settings, "headword_custom_order", latin_order),
        getattr(self.settings, "headword_custom_fold_accents", True),
    )
