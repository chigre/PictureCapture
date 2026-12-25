"""Physical ReviewWindow page workflow owner.

No import of the heavyweight app module; original Tk callback signatures remain.
"""
from __future__ import annotations

from .section_draft import ready_for_transition
from .settings.publication_guard import publish_project_settings
from ..preprocess.page_pixels import decoder_has_normalized_gray_pixels, normalize_owned_decoder_rgb
from ..profile.semantics import geometry_analysis_image
from ..processing import derive_geometry as _canonical_derive_geometry
from .rgb_resize import dense_review_gray_source, finish_compact_review_crop, resize_review_crop

from dataclasses import dataclass
from hashlib import sha256
from tkinter import TclError
from typing import TYPE_CHECKING

from ..runtime.source_file_stamp import source_file_digest, source_file_stamp
from .page_load_freshness import decode_observed_page, page_load_source_stamp
from .page_load_payload import (prepare_page_display, read_observed_pdic,
                                read_observed_ppp, read_observed_sections, read_optional_page_ocr)
from .appearance import normalize_appearance_mode, themed_display_image
from .overlay_layout_helpers import review_auto_fit_zoom
from PIL import Image as _PillowImage
from ..proofreading.save_notices import (
    EVIDENCE_WARNING, MANUAL_PENDING_WARNING, SETTINGS_WARNING, ReviewEditorTextConflict,
    ReviewSaveSourceChanged, add_review_save_warning,
    manual_selection_pending,
)

if TYPE_CHECKING:
    import tkinter as tk
    from pathlib import Path
    from ..models import Entry as WordEntry
    from PIL import Image


@dataclass(frozen=True)
class ReviewPageDeps:
    """Original module bindings captured fresh on dispatch."""
    tk: object
    replace: object
    Image: object
    json: object
    threading: object
    Path: object
    ocr_cache_root: object
    ppp_read_path_for_image: object
    pdic_path: object
    read_pdic: object
    normalize_page_rgb: object
    effective_page_settings: object
    page_template_analysis_image: object
    derive_geometry: object
    read_page_sections: object
    sort_entries_reading_order: object
    read_ppp: object
    _review_crop_context: object
    _review_line_box: object
    settings_path: object

def retire_review_prefetch(view):
    """Fence optional neighbors even when Tk destroys Review via its parent."""
    with view._prefetch_lock:
        view._prefetch_closed = True
        view._prefetch_anchor = (None, -1)
        for payload in view._prefetched_pages.values():
            _release_prefetch_pixels(payload)
        view._prefetched_pages.clear()
    # An in-flight worker retires its own slot and closes its own buffers.


def bind_review_prefetch_retirement(view):
    """Stop derived work for native window destruction, not child-row removal."""
    def on_destroy(event):
        if event.widget is view:
            retire_review_prefetch(view)
            from .review_reference_workflow import retire_reference_index
            from .review_workspace_workflow import retire_review_render
            retire_reference_index(view)
            retire_review_render(view)

    view.bind("<Destroy>", on_destroy, add="+")


def _finish_close_review(self, deps: ReviewPageDeps) -> None:
    tk = deps.tk
    if self.parent.review_window is self:
        self.parent.review_window = None
    retire_review_prefetch(self)
    from .review_reference_workflow import retire_reference_index
    from .review_workspace_workflow import retire_review_render
    retire_reference_index(self)
    retire_review_render(self)
    self.parent._invalidate_ui_worker(self._review_render_worker_key)
    self.parent._invalidate_ui_worker(f"review-reference-index-{id(self)}")
    self.parent._invalidate_ui_worker(f"focused-filter-scan-{id(self)}")
    self.parent._invalidate_ui_worker(f"focused-filter-scan-rest-{id(self)}")
    self.parent._invalidate_ui_worker(f"focused-filter-render-{id(self)}")
    self.parent._invalidate_ui_worker(f"focused-filter-prefetch-{id(self)}")
    self._filter_batch_render_cache.clear()
    self._filter_prefetch_key = None
    if self._filter_save_job is not None:
        try:
            self.after_cancel(self._filter_save_job)
        except tk.TclError:
            pass
        self._filter_save_job = None
    if self._review_auto_zoom_job is not None:
        try:
            self.after_cancel(self._review_auto_zoom_job)
        except tk.TclError:
            pass
        self._review_auto_zoom_job = None
    self._network_lookup_serial += 1
    if self._network_lookup_job is not None:
        try:
            self.after_cancel(self._network_lookup_job)
        except tk.TclError:
            pass
        self._network_lookup_job = None
    if self._network_poll_job is not None:
        try:
            self.after_cancel(self._network_poll_job)
        except tk.TclError:
            pass
        self._network_poll_job = None
    self._network_pending_serials.clear()
    self.parent.clear_review_entry_highlight()
    from .review_trace_lifecycle import cancel_review_after_callbacks, dispose_closed_review_resources
    cancel_review_after_callbacks(self)
    self.destroy()
    dispose_closed_review_resources(self)
    self.parent.redraw()


def _has_unreported_simplified_input(self) -> bool:
    """Detect textbox edits without treating the automatic √ as human text."""
    from ..proofreading.direct_review_save import has_current_simplified_edit

    rows = self._bound_row_entries()
    displays = getattr(self, "simplified_vars", ())
    actuals = getattr(self, "simplified_actual_values", ())
    flags = getattr(self, "simplified_manual_flags", ())
    for i, row in enumerate(rows):
        if i >= len(displays):
            continue
        actual = actuals[i] if i < len(actuals) else None
        manual = bool(flags[i]) if i < len(flags) else False
        if has_current_simplified_edit(
            self, row, self.vars[i].get().strip(),
            str(displays[i].get()).strip(), actual, manual,
        ):
            return True
    return False


def _owns_rendered_original_rows(self, rows) -> bool:
    live_entries = getattr(self.parent, "entries", None)
    rendered_stem = getattr(self, "_rendered_page_stem", None)
    if len(rows) != len(self.vars) or (
        rendered_stem is not None
        and rendered_stem != getattr(self.parent.current_page, "stem", None)
    ):
        return False
    if live_entries is None:
        return True
    row_ids = {id(row) for row in rows}
    return len(rows) == len(live_entries) == len(row_ids) and row_ids == {
        id(row) for row in live_entries
    }


def _owns_rendered_simplified_rows(self, rows) -> bool:
    """Only current visible column cardinality, not historical metadata."""
    variables = getattr(self, "simplified_vars", None)
    return variables is None or len(variables) == len(rows)



def _refuse_batch_review_write(self) -> bool:
    state = self.parent.__dict__
    if (state.get("_batch_reload_required_page") is not None
            or state.get("_batch_finishing", False)
            or (state.get("_batch_active", False)
                and not state.get("_batch_foreground_pages", False)
                and not state.get("_batch_allow_pdic_edits", False))):
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set("后台结果尚未确认或当前任务只读；校对输入仍保留，未保存。")
        return True
    return False


def _refuse_uncertain_review_save(self) -> bool:
    if not getattr(self.parent, "_deferred_save_uncertain", False):
        return False
    self._r3_autosave_unconfirmed = True
    self.parent.status_var.set(
        "先前校对保存结果未确认；输入仍保留，请核对磁盘与校对窗口后重试。"
    )
    return True


def _finish_committed_review_save(self, evidence_before) -> bool:
    """Finish a direct save without recording or validating history."""
    from .review_transaction_actions import invalidate_review_history

    pending = manual_selection_pending(self.parent)
    self._r3_autosave_unconfirmed = pending
    try:
        self.parent.settings.review_zoom_percent = self._stored_review_zoom_percent()
    except Exception:
        pass
    if pending:
        self.parent.status_var.set(MANUAL_PENDING_WARNING)
    else:
        try:
            failed = bool(self._review_evidence_after_save(evidence_before))
        except Exception:
            failed = True
        if failed:
            add_review_save_warning(self.parent, EVIDENCE_WARNING)
            try:
                status = self.parent.status_var
                notice = str(status.get()).strip()
                status.set(f"{notice} {EVIDENCE_WARNING}".strip())
            except (TclError, RuntimeError, AttributeError):
                pass
    try:
        invalidate_review_history(self)
    except Exception:
        self.__dict__.pop("_r3_saved_edit_history", None)
    return not pending



def _commit_current_review(self) -> bool:
    """Single direct writer for ordinary Save and periodic autosave."""
    from ..proofreading.direct_review_save import direct_save_review
    # Evidence is opt-in; even an unavailable diagnostic reader is harmless.
    try:
        evidence_before = self._review_evidence_before_save()
    except Exception:
        evidence_before = None
    direct_save_review(self)
    return _finish_committed_review_save(self, evidence_before)


def autosave_commit(self, deps: ReviewPageDeps) -> bool:
    """Commit review edits for the shared main-window autosave timer."""
    if _refuse_batch_review_write(self):
        return True
    if getattr(self, "_filter_rows_active", False):
        # This periodic timer cannot authorize replay of a write whose
        # launch or disk outcome must be checked before an explicit retry.
        if not (
            getattr(self, "_filter_save_uncertain_pages", None)
            or getattr(self, "_filter_save_launch_failed", False)
        ):
            self._flush_focused_changes_now()
        # A clean filtered-review view has no PDIC write to acknowledge.
        # Return False so the shared main autosave timer can persist any
        # independently edited main-canvas text. Previously this always
        # returned True and silently consumed every main autosave tick.
        unsettled = bool(
            getattr(self, "_filter_save_running", False)
            or getattr(self, "_filter_pending_changes", None)
            or getattr(self, "_filter_save_uncertain_pages", None)
            or getattr(self, "_filter_save_launch_failed", False)
        )
        if unsettled:
            # Never fall back to an ordinary main-canvas write while a
            # focused transaction may still publish to that PDIC. That
            # risks overwriting the human focused edit instead.
            self.parent.status_var.set(
                "筛选校对尚有未保存或未确认修改，本次自动保存尚未完成；"
                "文字仍保留，请核对筛选写入后再次保存。"
            )
            return True
        return False
    if not self.parent.project or not self.parent.current_page:
        return False
    if _refuse_uncertain_review_save(self):
        return True
    state = self.parent._foreground_batch_state(self.parent.current_index)
    if state == "processing":
        # Processing owns this page: do not publish review text or let a
        # separate PPP save acknowledge its uncommitted human input.
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set(
            "后台正在处理当前页；校对文字未保存或未确认，输入仍保留，请处理结束后重试。"
        )
        return True
    # A partial async repaint, an obsolete page or reloaded Entry objects
    # cannot acknowledge a ReviewWindow autosave. A True refusal blocks the
    # shared main timer from writing stale buffers over the same PDIC.
    row_entries = self._bound_row_entries()
    if not _owns_rendered_original_rows(self, row_entries):
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set(
            "校对行绑定已变化，本次自动保存未确认；人工输入仍保留，请核对页面后重试。"
        )
        return True
    # Wait for the current editor column to be constructed. Historical
    # simplified metadata is not part of save authority.
    if not _owns_rendered_simplified_rows(self, row_entries):
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set(
            "简体校对行尚未完整绑定，本次自动保存未确认；"
            "文字仍保留，请页面刷新后重试。"
        )
        return True
    # A failure at ANY later stage must keep the review text unconfirmed.
    # Clear this after an unchanged no-op or a successful direct write.
    self._r3_autosave_unconfirmed = True
    from ..proofreading.main_editor_sync import bridge_main_canvas_text_into_review
    bridge_main_canvas_text_into_review(self)
    word_dirty = any(
        self.vars[i].get().strip() != row_entries[i].word
        for i in range(len(self.vars))
    )
    current_stem = self.parent.current_page.stem
    simplified_dirty = (
        current_stem in self._simplified_dirty_pages
        or _has_unreported_simplified_input(self)
    )
    dirty = word_dirty or simplified_dirty or manual_selection_pending(self.parent)
    if state == "pending" and dirty and not self.parent._claim_page_for_manual_edit():
        # The caller consumes True to prevent a competing main-canvas write.
        # PPP may then save independently: its success is NOT proof that these
        # review words were committed. Keep the warning across both paths.
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set(
            "后台待处理页面未能取得人工编辑权限；当前输入未保存且仍保留，请停止处理后重试。"
        )
        return True
    if not dirty:
        # The main-canvas buffers have already been reconciled above.
        # If either view really changed, bridge_main_canvas_text_into_review
        # staged the new text and dirty is True. A genuinely unchanged review
        # may now safely consume this no-op without a redundant PDIC write.
        self._r3_autosave_unconfirmed = False
        return True
    _commit_current_review(self)
    return True


def _review_evidence_before_save(self, deps: ReviewPageDeps) -> list[WordEntry] | None:
    """Read the pre-edit on-disk PDIC only for explicit project-local opt-in."""
    pdic_path = deps.pdic_path
    read_pdic = deps.read_pdic
    if not bool(getattr(
        getattr(self.parent, "settings", None), "proofreading_event_capture", False
    )):
        return None
    page = getattr(self.parent, "current_page", None)
    if page is None or getattr(self.parent, "project", None) is None:
        return None
    self.__dict__["_review_evidence_source_fingerprints"] = None
    self.__dict__["_review_evidence_prior_pdic_sha256"] = None
    self.__dict__["_review_evidence_source_page"] = page
    try:
        from ..proofreading.events import sha256_file
        saved = pdic_path(page)
        prior_sha = sha256_file(saved)
        previous = read_pdic(saved)
        if prior_sha is None or sha256_file(saved) != prior_sha:
            return None
        self.__dict__["_review_evidence_prior_pdic_sha256"] = prior_sha
        from ..proofreading.capture import verified_ocr_preedit_fingerprints
        cache_fn = getattr(self.parent, "_paddle_cache_path", None)
        cache = cache_fn() if callable(cache_fn) else None
        self.__dict__["_review_evidence_source_fingerprints"] = (
            verified_ocr_preedit_fingerprints(cache, pdic_path(page))
        )
        return previous
    except (OSError, ValueError, TypeError):
        return None


def _review_evidence_after_save(self, deps: ReviewPageDeps, previous: list[WordEntry] | None) -> bool:
    """Return whether optional evidence failed, without replacing save notices."""
    if previous is None:
        return False
    page = getattr(self.parent, "current_page", None)
    project = getattr(self.parent, "project", None)
    owned_page = self.__dict__.pop("_review_evidence_source_page", None)
    if page is None or project is None or page != owned_page:
        return False
    try:
        from ..proofreading.capture import capture_saved_review_rename
        source = self.__dict__.pop("_review_evidence_source_fingerprints", None)
        prior_sha = self.__dict__.pop("_review_evidence_prior_pdic_sha256", None)
        capture_saved_review_rename(
            project_root=project.root, page=page, prior_pdic_entries=previous,
            source_fingerprints=source, prior_pdic_sha256=prior_sha,
        )
    except (OSError, ValueError, TypeError):
        return True
    return False


def _safe_review_save_failure(error: Exception) -> str:
    """Privacy-safe, ACTIONABLE error code; never interpolate user paths/text."""
    if isinstance(error, TclError):
        return "校对编辑框暂不可读取，请核对当前行后重试"
    message = str(error)
    recovery_error = "R3-RECOVERY：检测到未完成写入的恢复标记，请保留输入并核对当前页"
    if message.startswith(("校对恢复标记", "校对文件部分写入")) and "恢复标记" in message:
        return recovery_error
    if isinstance(error, TimeoutError) and message.startswith("校对文件正在写入或恢复"):
        return "R3-BUSY：校对文件正在写入或恢复，两边的输入仍保留，请稍后重试"
    if isinstance(error, UnicodeError):
        return "R3-TEXT：编辑框内有无法写入的损坏字符，请全选该词并粘贴完整文字后重试"
    if isinstance(error, ReviewEditorTextConflict):
        return "R3-CONFLICT：主界面与校对窗口有不同的未保存文字，请核对两边后重试"
    if isinstance(error, ReviewSaveSourceChanged):
        return "R3-SOURCE：校对文件在保存期间已改变，请核对外部编辑与当前输入后重试"
    if isinstance(error, OSError):
        return "R3-IO：文件写入或磁盘权限失败，请检查目标目录与磁盘空间"
    if "恢复标记" in message or "recovery" in message or "inflight" in message:
        return recovery_error
    if "来源" in message or "归属" in message or "source" in message:
        return "当前页面或编辑框发生变化，请核对后重试"
    if "简体" in message or "未确认" in message or "输入" in message:
        return "R3-PENDING：存在未确认的简体或原词输入，不允许丢弃"
    return "R3-UNKNOWN：本次写入未得到确认，请检查原词、恢复标记及磁盘权限"



def save(self, deps: ReviewPageDeps, *, redraw_main: bool = True) -> bool:
    if _refuse_batch_review_write(self):
        return False
    if getattr(self, "_filter_rows_active", False):
        self._flush_focused_changes_now()
        unresolved = bool(
            getattr(self, "_filter_save_running", False)
            or getattr(self, "_filter_pending_changes", None)
            or getattr(self, "_filter_save_uncertain_pages", None)
            or getattr(self, "_filter_save_launch_failed", False)
        )
        if unresolved:
            self.parent.status_var.set(
                "筛选校对仍有未确认的写入结果或未保存的人工修改；"
                "禁止离开当前页面，请核对 PDIC 后显式重试。"
            )
        return not unresolved
    if _refuse_uncertain_review_save(self):
        return False
    settings_path = deps.settings_path
    self._r3_autosave_unconfirmed = True
    state = self.parent._foreground_batch_state(self.parent.current_index)
    if state == "processing":
        self.parent.status_var.set("当前页正在后台处理，校对窗口保持只读，未写入 PDIC。")
        return False
    row_entries = self._bound_row_entries()
    if not _owns_rendered_original_rows(self, row_entries):
        self.parent.status_var.set(
            "原词校对行尚未完整绑定，显式保存未确认；"
            "人工输入仍保留，请核对页面后重试。"
        )
        return False
    if not _owns_rendered_simplified_rows(self, row_entries):
        self.parent.status_var.set(
            "简体校对行尚未完整绑定，显式保存未确认；"
            "人工输入仍保留，请核对页面后重试。"
        )
        return False
    from ..proofreading.main_editor_sync import bridge_main_canvas_text_into_review
    try:
        bridge_main_canvas_text_into_review(self)
        if state == "pending":
            word_dirty = any(
                variable.get().strip() != entry.word
                for entry, variable in zip(row_entries, self.vars)
            )
            simplified_dirty = bool(
                self.parent.current_page and (
                    self.parent.current_page.stem in self._simplified_dirty_pages
                    or _has_unreported_simplified_input(self)
                )
            )
    except TclError as error:
        self.parent.status_var.set(f"校对保存未完成：{_safe_review_save_failure(error)}。")
        return False
    except (OSError, RuntimeError, ValueError):
        self.parent.status_var.set(
            "主界面与校对窗口的文本或来源存在冲突，未保存；"
            "两边的输入仍保留，请核对词条后重试。"
        )
        return False
    if state == "pending":
        if not (word_dirty or simplified_dirty or manual_selection_pending(self.parent)):
            # Browsing a pending page must not accidentally reserve it.
            self.parent.settings.review_zoom_percent = self._stored_review_zoom_percent()
            self._r3_autosave_unconfirmed = False
            return True
        if not self.parent._claim_page_for_manual_edit():
            return False
    try:
        if _commit_current_review(self) is False:
            return False
    except (OSError, RuntimeError, ValueError, UnicodeError, TclError) as error:
        # Only fixed diagnostic classes go to the UI. Do not print exception
        # arguments, filenames, user words or machine paths.
        reason = _safe_review_save_failure(error)
        self.parent.status_var.set(
            f"校对保存未完成：{reason}；原词输入仍保留，请核对后重试。"
        )
        if redraw_main:
            from tkinter import messagebox
            messagebox.showerror(
                "校对保存未完成",
                f"{reason}\n本次输入未被清空；请核对后重试。",
                parent=self,
            )
        return False
    settings_failed = False
    project = self.parent.project
    if project:
        try:
            publish_project_settings(self.parent, project, self.parent.settings,
                                     settings_path(project.root), label="校对显示参数")
        except (OSError, RuntimeError, ValueError):
            # The text transaction already committed. Never turn an
            # optional settings failure into a request to repeat PDIC save.
            settings_failed = True
            add_review_save_warning(self.parent, SETTINGS_WARNING)
    if redraw_main:
        try:
            self.parent.redraw()
        except (RuntimeError, TclError):
            pass
    if settings_failed:
        try:
            status = self.parent.status_var
            notice = str(status.get()).strip()
            if SETTINGS_WARNING not in notice:
                status.set(f"{notice} {SETTINGS_WARNING}".strip())
        except (TclError, RuntimeError, AttributeError):
            pass
    return True


def _reset_rows_scroll_top(self, deps: ReviewPageDeps) -> None:
    """Return the proofreading crop/text viewport to its first row."""
    tk = deps.tk
    try:
        self.canvas.yview_moveto(0.0)
    except tk.TclError:
        return
    # render_rows() rebuilds row widgets and their final scrollregion is
    # established on idle; repeat once then so a previous page's scroll
    # position cannot be restored by the pending geometry update.
    def reset_after_layout() -> None:
        try:
            if self.canvas.winfo_exists():
                self.canvas.yview_moveto(0.0)
        except tk.TclError:
            pass
    self.after_idle(reset_after_layout)


def _prefetch_path_signature(deps: ReviewPageDeps, path: Path) -> tuple[bool, int, int]:
    try:
        stat = path.stat()
        return True, int(stat.st_size), int(stat.st_mtime_ns)
    except OSError:
        return False, 0, 0


def _prefetch_image_signature(page: Path) -> tuple[tuple[int, ...], bytes] | object:
    try:
        return source_file_digest(page, stamp=source_file_stamp)
    except OSError:
        # Each failed observation invalidates any cached or in-flight image.
        return object()


def _prefetch_section_content_digest(path: Path) -> bytes | None | object:
    """Pin SECTION content even when an external copy preserves size/mtime.

    A missing SECTION is a legitimate empty reading-order source. A present
    but unreadable one must not produce a stable cache-validation witness.
    Stream bytes in bounded chunks instead of loading an arbitrary sidecar
    into memory; this is a signature, not an atomic file transaction.
    """
    try:
        digest = sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(65536), b""):
                digest.update(chunk)
        return digest.digest()
    except FileNotFoundError:
        return None
    except OSError:
        return object()


def _page_prefetch_signature_for(cls, deps: ReviewPageDeps, project_root: Path, page: Path) -> tuple:
    ocr_cache_root = deps.ocr_cache_root
    ppp_read_path_for_image = deps.ppp_read_path_for_image
    pdic_path = deps.pdic_path
    from ..persistence.project_storage import page_sections_read_path_for_image

    cache = ocr_cache_root(project_root) / f"{page.stem}.json"
    ppp = ppp_read_path_for_image(page)
    section_path = page_sections_read_path_for_image(page)
    return (
        (str(page), _prefetch_image_signature(page)),
        cls._prefetch_path_signature(pdic_path(page)),
        cls._prefetch_path_signature(ppp),
        cls._prefetch_path_signature(cache),
        # SECTION controls the cached Entry reading order. Its resolved path
        # also changes when a canonical sidecar supersedes a migrated copy.
        (str(section_path), cls._prefetch_path_signature(section_path),
         _prefetch_section_content_digest(section_path)),
    )


def _page_prefetch_signature(self, deps: ReviewPageDeps, page: Path) -> tuple:
    project = self.parent.project
    if project is None:
        return ()
    return self._page_prefetch_signature_for(project.root, page)


def _review_prefetch_key(self, deps: ReviewPageDeps) -> tuple:
    # repr(AppSettings) intentionally includes every persisted geometry and
    # review option.  Invalidation is conservative: an unrelated setting
    # change may discard a prefetched crop, but a stale crop is never used.
    viewer_width = max(1, int(self.parent.canvas.winfo_width()))
    return (
        repr(self.parent.settings),
        ("auto",) if getattr(self, "review_zoom_auto", False)
        else ("fixed", round(float(self.review_zoom), 6)),
        round(float(self.parent.view_scale), 6),
        viewer_width,
    )


def _take_prefetched_page(self, deps: ReviewPageDeps, index: int) -> dict | None:
    if not self.parent.project or not (0 <= index < len(self.parent.project.images)):
        return None
    with self._prefetch_lock:
        payload = self._prefetched_pages.pop(index, None)
    if payload is None:
        return None
    accepted = False
    try:
        page = self.parent.project.images[index]
        if payload.get("project_root") != str(self.parent.project.root):
            return None
        if "page_load_source_stamp" in payload:
            expected = payload["page_load_source_stamp"]
            if expected is None or expected != page_load_source_stamp(
                page, self.parent.project.root, pdic_path=deps.pdic_path,
                ppp_read_path=deps.ppp_read_path_for_image, ocr_root=deps.ocr_cache_root,
            ):
                return None
        if payload.get("signature") != self._page_prefetch_signature(page):
            return None
        if payload.get("review_key") != self._review_prefetch_key():
            return None
        accepted = True
        return payload
    finally:
        if not accepted:
            _release_prefetch_pixels(payload)



# PIL RGB pixel storage can occupy four bytes per pixel. Count source,
# scaled display and every scaled review crop, not compressed PNG sizes.
# These bounds apply only to retained optional PIL pixels, not process RSS.
_REVIEW_PREFETCH_CACHE_BYTES = 96 * 1024 * 1024
_REVIEW_PREFETCH_PAGE_BYTES = 48 * 1024 * 1024


def _prefetch_pixel_bytes(size) -> int:
    return int(size[0]) * int(size[1]) * 4


def _prefetch_gray_plane(image, boxes, *, grayscale, zoom, reserved_bytes):
    """Use a private plane only if every crop fits with conservative scratch headroom."""
    if not grayscale or not 0 < zoom < 1 or type(image) is not _PillowImage.Image:
        return None
    # The normal RGB budget remains authoritative. This extra witness ensures
    # the optimization does not trade faster resampling for a larger peak.
    if image.mode != "RGB" or "transparency" in image.info:
        return None
    retained = reserved_bytes + image.width * image.height
    for box in boxes:
        if (not isinstance(box, (tuple, list)) or len(box) != 4
                or any(type(value) is not int for value in box)):
            return None
        w, h = box[2] - box[0], box[3] - box[1]
        if w <= 0 or h <= 0:
            return None
        size = (max(1, round(w * zoom)), max(1, round(h * zoom)))
        scaled_bytes = _prefetch_pixel_bytes(size)
        # Source strip, resampling intermediate and final RGB coexist briefly.
        if retained + w * h + size[0] * size[1] + scaled_bytes > _REVIEW_PREFETCH_PAGE_BYTES:
            return None
        retained += scaled_bytes
    try:
        return dense_review_gray_source(image, boxes, grayscale=True, zoom=zoom)
    except (OSError, MemoryError):
        # Optional acceleration must not discard an otherwise valid prefetch.
        return None


def _prefetch_payload_pixel_bytes(payload: dict) -> int:
    images = [payload.get("image"), payload.get("display_image")]
    images.extend(payload.get("review_crops") or ())
    return sum(_prefetch_pixel_bytes(image.size) for image in images if image is not None)


def _release_prefetch_pixels(payload: dict, *, keep=()) -> None:
    """Close private cache pixels only; callers transfer adopted images explicitly."""
    keep_ids = {id(image) for image in keep}
    owned = {}
    for image in (payload.get("image"), payload.get("display_image"),
                  *(payload.get("review_crops") or ())):
        if isinstance(image, _PillowImage.Image) and id(image) not in keep_ids:
            owned[id(image)] = image
    for image in owned.values():
        image.close()


def _store_prefetched_page(cache: dict, page_index: int, payload: dict, anchor_index: int) -> bool:
    """Keep only nearby, bounded optional pixels; a miss is always safe."""
    if abs(page_index - anchor_index) != 1:
        return False
    if _prefetch_payload_pixel_bytes(payload) > _REVIEW_PREFETCH_PAGE_BYTES:
        return False
    previous = cache.get(page_index)
    if previous is not None and previous is not payload:
        _release_prefetch_pixels(previous)
    cache[page_index] = payload
    for index in tuple(cache):
        if abs(index - anchor_index) != 1:
            _release_prefetch_pixels(cache.pop(index))
    while len(cache) > 4 or sum(
        _prefetch_payload_pixel_bytes(value) for value in cache.values()
    ) > _REVIEW_PREFETCH_CACHE_BYTES:
        stale = max(cache, key=lambda i: (abs(i - anchor_index), i != page_index))
        removed = cache.pop(stale)
        # The worker retains ownership of a rejected incoming payload.
        if removed is not payload:
            _release_prefetch_pixels(removed)
    return page_index in cache


def _complete_prefetch_worker(self, project, page_index, payload, owned_pixels) -> None:
    """Keep the in-flight reservation until private pixel cleanup completes."""
    transferred = False
    try:
        with self._prefetch_lock:
            latest = self._prefetch_anchor
            if (payload is not None and not self._prefetch_closed
                    and latest[0] is project):
                cache = self._prefetched_pages
                try:
                    transferred = _store_prefetched_page(cache, page_index, payload, latest[1])
                except Exception:
                    # Publication can fail after inserting the candidate.
                    # Retract it before the UI can adopt pixels we still own.
                    if cache.get(page_index) is payload:
                        cache.pop(page_index)
                    raise
    finally:
        try:
            if not transferred:
                _release_prefetch_pixels(owned_pixels)
        finally:
            with self._prefetch_lock:
                self._prefetch_inflight.discard(page_index)


def _schedule_adjacent_preload(self, deps: ReviewPageDeps) -> None:
    replace = deps.replace
    Image = deps.Image
    json = deps.json
    threading = deps.threading
    Path = deps.Path
    ocr_cache_root = deps.ocr_cache_root
    ppp_read_path_for_image = deps.ppp_read_path_for_image
    pdic_path = deps.pdic_path
    read_pdic = deps.read_pdic
    normalize_page_rgb = deps.normalize_page_rgb
    effective_page_settings = deps.effective_page_settings
    page_template_analysis_image = deps.page_template_analysis_image
    derive_geometry = deps.derive_geometry
    read_page_sections = deps.read_page_sections
    sort_entries_reading_order = deps.sort_entries_reading_order
    read_ppp = deps.read_ppp
    _review_crop_context = deps._review_crop_context
    _review_line_box = deps._review_line_box
    project = self.parent.project
    if project is None or self.parent.current_index < 0 or self.parent.image is None:
        return
    # Capture every Tk-derived value on the UI thread. The worker below
    # touches only filesystem/PIL/pure-Python geometry functions.
    settings_snapshot = replace(self.parent.settings)
    review_zoom = max(0.01, float(self.review_zoom))
    review_zoom_auto = bool(getattr(self, "review_zoom_auto", False))
    image_area_width = getattr(self, "_review_image_area_width", None)
    auto_width = image_area_width() if review_zoom_auto and callable(image_area_width) else None
    view_scale = float(self.parent.view_scale)
    appearance_mode = normalize_appearance_mode(getattr(self.parent, "appearance_mode", None))
    binary = getattr(self.parent, "binary_preview_var", None)
    prepare_display = binary is None or not binary.get()
    viewer_width = max(1, int(self.parent.canvas.winfo_width()))
    review_key = self._review_prefetch_key()
    project_root = str(project.root)
    anchor_index = int(self.parent.current_index)
    targets = [
        i for i in (anchor_index - 1, anchor_index + 1)
        if 0 <= i < len(project.images)
    ]
    with self._prefetch_lock:
        # Publish only Tk-thread snapshots to optional prefetch workers.
        self._prefetch_anchor = (project, anchor_index)
        for cached_index in tuple(self._prefetched_pages):
            if cached_index not in targets:
                _release_prefetch_pixels(self._prefetched_pages.pop(cached_index))
    for index in targets:
        page = project.images[index]
        with self._prefetch_lock:
            # At most two adjacent-page builds can hold decoded images at once.
            # Saturation is a cache miss, never a barrier to foreground loads.
            if (self._prefetch_closed or index in self._prefetch_inflight
                    or len(self._prefetch_inflight) >= 2):
                continue
            self._prefetch_inflight.add(index)

        def worker(
            page_index=index, page_path=page,
            local_settings=settings_snapshot, local_review_zoom=review_zoom,
            local_review_zoom_auto=review_zoom_auto, local_auto_width=auto_width,
            local_view_scale=view_scale, local_viewer_width=viewer_width,
            local_review_key=review_key, local_project_root=project_root,
            local_anchor_index=anchor_index, local_appearance=appearance_mode,
            local_prepare_display=prepare_display,
        ) -> None:
            payload = None
            image = analysis_image = display_image = gray_page = None
            review_crops = []
            def still_needed_locked():
                latest_project, latest_anchor = self._prefetch_anchor
                return (not self._prefetch_closed and latest_project is project
                        and abs(page_index - latest_anchor) == 1)

            def still_needed():
                with self._prefetch_lock:
                    return still_needed_locked()

            try:
                if not still_needed():
                    return
                # Hash source files off the Tk thread. Check the cache here,
                # using the captured project rather than the live UI owner.
                expected_signature = self._page_prefetch_signature_for(
                    Path(local_project_root), page_path,
                )
                def observe_sources():
                    return page_load_source_stamp(
                        page_path, Path(local_project_root), pdic_path=pdic_path,
                        ppp_read_path=ppp_read_path_for_image, ocr_root=ocr_cache_root,
                    )

                if not still_needed():
                    return
                expected_stamp = observe_sources()
                if expected_stamp is None:
                    return
                with self._prefetch_lock:
                    if not still_needed_locked():
                        return
                    cached = self._prefetched_pages.get(page_index)
                    if (cached is not None
                            and cached.get("project_root") == local_project_root
                            and cached.get("signature") == expected_signature
                            and cached.get("page_load_source_stamp") == expected_stamp
                            and cached.get("review_key") == local_review_key):
                        return
                    del cached
                local_ppp_path = ppp_read_path_for_image(page_path)
                decoded = decode_observed_page(
                    page_path, expected_stamp, open_image=Image.open, dpi=lambda _info: None,
                    normalize=lambda opened: normalize_owned_decoder_rgb(opened, normalize_page_rgb),
                    grayscale=lambda opened: decoder_has_normalized_gray_pixels(opened, normalize_page_rgb),
                    accept=lambda opened: _prefetch_pixel_bytes(opened.size) <= _REVIEW_PREFETCH_PAGE_BYTES,
                    should_continue=still_needed,
                )
                if decoded is None:
                    return
                image, _, grayscale = decoded
                # Obsolete optional work must stop at the next phase boundary.
                if not still_needed():
                    return
                display_size = (
                    max(1, round(image.width * local_view_scale)),
                    max(1, round(image.height * local_view_scale)),
                )
                pixel_bytes = _prefetch_pixel_bytes(image.size)
                display_bytes = _prefetch_pixel_bytes(display_size)
                reserve_light_display = local_prepare_display and local_appearance == "light"
                if reserve_light_display:
                    pixel_bytes += display_bytes
                if pixel_bytes > _REVIEW_PREFETCH_PAGE_BYTES:
                    return
                entries = read_observed_pdic(pdic_path(page_path), expected_stamp, reader=read_pdic)
                if not still_needed():
                    return
                effective_settings = effective_page_settings(
                    local_settings, image.size, page_index,
                )
                analysis_image = geometry_analysis_image(
                    image, effective_settings, page_index, prepare=page_template_analysis_image,
                    allow_borrow=derive_geometry is _canonical_derive_geometry,
                )
                try:
                    geometry = derive_geometry(analysis_image, effective_settings)
                finally:
                    if analysis_image is not image and isinstance(analysis_image, _PillowImage.Image):
                        analysis_image.close()
                    analysis_image = None
                if not still_needed():
                    return
                sections = read_observed_sections(
                    page_path, expected_stamp, source_size=image.size, reader=read_page_sections,
                )
                if not still_needed():
                    return
                entries = sort_entries_reading_order(entries, geometry, sections)
                if not still_needed():
                    return
                polygons = read_observed_ppp(local_ppp_path, expected_stamp, reader=read_ppp)
                if not still_needed():
                    return
                cache_path = ocr_cache_root(Path(local_project_root)) / f"{page_path.stem}.json"
                ocr_payload = read_optional_page_ocr(cache_path, json_module=json)

                if not still_needed():
                    return
                auto_crop_witness = None
                if not local_review_zoom_auto or (local_auto_width and entries):
                    review_settings, review_geometry = _review_crop_context(
                        image, local_settings, local_viewer_width, page_index
                    )
                    boxes = []
                    for row, entry in enumerate(entries):
                        if not still_needed():
                            return
                        next_entry = entries[row + 1] if row + 1 < len(entries) else None
                        boxes.append(_review_line_box(entry, review_geometry, image, review_settings, next_entry))
                    crop_zoom = (
                        review_auto_fit_zoom(max(box[2] - box[0] for box in boxes), local_auto_width, 0.99)
                        if local_review_zoom_auto else local_review_zoom
                    )
                    crop_bytes_before = pixel_bytes
                    gray_page = _prefetch_gray_plane(
                        image, boxes, grayscale=grayscale, zoom=crop_zoom,
                        reserved_bytes=pixel_bytes,
                    )
                    for box in boxes:
                        if not still_needed():
                            return
                        raw_size = (max(0, box[2] - box[0]), max(0, box[3] - box[1]))
                        crop_size = (
                            max(1, round(raw_size[0] * crop_zoom)),
                            max(1, round(raw_size[1] * crop_zoom)),
                        )
                        crop_bytes = _prefetch_pixel_bytes(crop_size)
                        if pixel_bytes + max(crop_bytes, _prefetch_pixel_bytes(raw_size)) > _REVIEW_PREFETCH_PAGE_BYTES:
                            if not local_review_zoom_auto:
                                return
                            # Skip only the oversized optional auto strips.
                            # Keep the validated source page and sidecars.
                            for crop in review_crops:
                                crop.close()
                            review_crops.clear()
                            pixel_bytes = crop_bytes_before
                            break
                        crop = (gray_page if gray_page is not None else image).crop(box)
                        review_crops.append(crop)
                        if gray_page is not None:
                            scaled = finish_compact_review_crop(crop, crop_size, Image.Resampling.LANCZOS)
                            crop.close()
                            review_crops[-1] = scaled
                            pixel_bytes += crop_bytes
                            continue
                        if crop.mode != "RGB":
                            converted = crop.convert("RGB")
                            crop.close()
                            review_crops[-1] = crop = converted
                        if crop.size != crop_size:
                            scaled = resize_review_crop(crop, crop_size, Image.Resampling.LANCZOS, grayscale=grayscale)
                            crop.close()
                            review_crops[-1] = scaled
                        pixel_bytes += crop_bytes
                    else:
                        if local_review_zoom_auto:
                            auto_crop_witness = (
                                local_auto_width, crop_zoom,
                                tuple((row.x, row.y, row.word) for row in entries),
                            )

                if gray_page is not None:
                    gray_page.close()
                    gray_page = None
                if not still_needed():
                    return
                # The commit only adopts a matching non-binary display.
                # Dark mode needs several private HSV/RGB buffers. Reserve
                # conservative temporary headroom or leave that transform
                # to the existing live fallback, without losing the source.
                dark_display_fits = pixel_bytes + display_bytes * 4 <= _REVIEW_PREFETCH_PAGE_BYTES
                if local_prepare_display and (reserve_light_display or dark_display_fits):
                    try:
                        display_image = prepare_page_display(
                            image, display_size, local_appearance, theme=themed_display_image,
                            resampling=Image.Resampling.LANCZOS, grayscale=grayscale,
                            probe_gray_rgb=True,
                        )
                    except (OSError, RuntimeError, ValueError, MemoryError):
                        # An optional display failure does not invalidate the
                        # decoded source, sidecars or their freshness witness.
                        display_image = None
                if not still_needed():
                    return
                # A file rewritten while it was being prefetched is rejected
                # rather than exposing a mixed old/new page snapshot.
                if expected_signature == self._page_prefetch_signature_for(
                    Path(local_project_root), page_path,
                ) and expected_stamp == observe_sources():
                    # Ordinary neighbor payloads deliberately do not authorize
                    # SECTION adoption. Main binds its own verified handle at commit.
                    payload = {
                        "page_load_source_stamp": expected_stamp,
                        "project_root": local_project_root,
                        "index": page_index,
                        "signature": expected_signature,
                        "review_key": local_review_key,
                        "image": image,
                        "entries": entries,
                        "polygons": polygons,
                        "ocr_payload": ocr_payload,
                        "review_crops": review_crops,
                        "review_auto_crop_witness": auto_crop_witness,
                        "display_size": display_size,
                        "display_image": display_image,
                        "appearance_mode": local_appearance,
                        "view_scale": local_view_scale,
                    }
            except Exception:
                payload = None
            finally:
                if gray_page is not None:
                    gray_page.close()
                _complete_prefetch_worker(self, project, page_index, payload, {
                    "image": image, "display_image": display_image,
                    "review_crops": review_crops,
                })

        # Optional prefetch must not disrupt the active ReviewWindow if the
        # OS cannot start another background thread. No worker ran, so its
        # finally cleanup cannot release this index; permit the next request
        # to retry and continue launching other adjacent pages.
        try:
            threading.Thread(
                target=worker, name=f"ReviewPrefetch-{page.stem}", daemon=True
            ).start()
        except (RuntimeError, OSError):
            with self._prefetch_lock:
                self._prefetch_inflight.discard(index)


def change_page(self, deps: ReviewPageDeps, delta: int) -> None:
    if getattr(self, "_filter_rows_active", False):
        self.change_filter_batch(delta)
        return
    if not ready_for_transition(self.parent):
        return
    target = self.parent.current_index + delta
    # Commit review edits without repainting the page we are about to leave.
    # A synchronous cache hit may use the completed save; a background miss
    # must revalidate any edits made while the target image is loading.
    saved = self.save(redraw_main=False)
    if saved is False:
        return
    # The parent skip flag covers all old-page saves, not just PDIC.
    # Preserve illustration-mode edits before granting it; never touch PPP
    # while a background task owns that file.
    polygon_mode = getattr(self.parent, "polygon_draw_var", None)
    try:
        if (not getattr(self.parent, "_batch_active", False)
                and polygon_mode is not None and polygon_mode.get()):
            self.parent._save_current_page_by_mode(sync_editors=False)
    except (OSError, RuntimeError, ValueError, TclError):
        self.parent.status_var.set("校对文字保存已完成，但插图保存未确认；已取消切页，请重试。")
        return
    # The main controller computes a relative destination from its pending
    # request, if any. Do not consume a cache for a different relative target.
    pending = getattr(self.parent, "_pending_page_index", None)
    preloaded = self._take_prefetched_page(target) if pending is None else None
    if preloaded is None:
        # Large pages often exceed the optional adjacent-cache budget.
        # Use the ordinary asynchronous controller, including its private
        # verified Review seed. Never carry the earlier save permission
        # across an asynchronous boundary: the old editor remains live.
        self.parent.change_page(delta, current_already_saved=False, async_allowed=True)
        return
    try:
        self.parent.change_page(
            delta, preloaded=preloaded, current_already_saved=True, async_allowed=False
        )
    finally:
        if preloaded is not None:
            # A completed page commit may adopt the source and render crops.
            # A refused commit owns neither. Tk has copied the display pixels.
            keep = (getattr(self.parent, "image", None),
                    *getattr(self, "_review_display_crops", ()))
            _release_prefetch_pixels(preloaded, keep=keep)

