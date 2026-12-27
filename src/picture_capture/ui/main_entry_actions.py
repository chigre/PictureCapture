"""Physical owner of main-canvas entry editing, OCR menus and aligned deletion."""
from __future__ import annotations

from .line_edit_lock import block_line_edit_if_locked
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    import tkinter as tk
    from ..models import Entry as WordEntry
    from .widgets.vertical_word import VerticalWordText

@dataclass(frozen=True)
class MainEntryActionsDeps:
    release_alpha_line_photos: object
    tk: object
    parameter_scale: object
    VerticalWordText: object
    resolve_wordslist_path: object
    _candidate_choice_rows: object
    _has_distinct_ocr_alternatives: object
    simplified_entry_key: object
    simplified_review_path_for_image: object
    read_simplified_records: object
    write_simplified_records: object


def _remove_entry_overlay(self, deps: MainEntryActionsDeps, entry: WordEntry) -> None:
    """Remove only the widgets/canvas items belonging to one headword row."""
    release_alpha_line_photos = deps.release_alpha_line_photos
    tk = deps.tk
    visuals = self.__dict__.get("_entry_visuals", {})
    record = visuals.pop(id(entry), None)
    if not record:
        return
    widgets = list(record.get("widgets") or [])
    canvas_items = list(record.get("canvas_items") or [])
    release_alpha_line_photos(self, canvas_items)
    for item in canvas_items:
        try:
            self.canvas.delete(item)
        except tk.TclError:
            pass
    for widget in widgets:
        try:
            widget.destroy()
        except tk.TclError:
            pass
        try:
            self.overlay_widgets.remove(widget)
        except ValueError:
            pass
    self.entry_editor_bindings = [
        (widget, bound_entry) for widget, bound_entry in self.entry_editor_bindings
        if bound_entry is not entry and widget not in widgets
    ]

def _entry_sequence_text(deps: MainEntryActionsDeps, index: int, total: int) -> str:
    """Format zero-based row numbers to one uniform width for the page."""
    width = max(1, len(str(max(1, int(total)))))
    return f"{int(index):0{width}d}"

def _refresh_entry_index_labels(self, deps: MainEntryActionsDeps) -> None:
    tk = deps.tk
    ordered = self._ordered_entries_reading_order()
    for index, entry in enumerate(ordered):
        record = self._entry_visuals.get(id(entry))
        widget = record.get("index_widget") if record else None
        if widget is not None:
            try:
                widget.configure(
                    text=self._entry_sequence_text(index, len(ordered)),
                    bg="#e6e6e6",
                    fg="#000000",
                )
            except tk.TclError:
                pass

def _update_entry_overlays_local(self, deps: MainEntryActionsDeps, *, removed: list[WordEntry] | None = None, added: list[WordEntry] | None = None,
) -> None:
    """Apply a checkbox edit without re-resizing the page or rebuilding all rows."""
    parameter_scale = deps.parameter_scale
    removed = removed or []
    added = added or []
    for entry in removed:
        self._remove_entry_overlay(entry)
    image = self.__dict__.get("image")
    hide_var = self.__dict__.get("hide_var")
    if image is None or (hide_var is not None and hide_var.get()):
        return
    # A pure removal needs no geometry recomputation at all: the deleted
    # row's canvas ids are already gone, and only the tiny numeric labels
    # need renumbering. This is the most common proofreading action.
    if not added:
        self._refresh_entry_index_labels()
        if self.cursor_canvas_xy is not None:
            self.draw_cursor_guides(*self.cursor_canvas_xy)
        else:
            self._set_idle_cursor_status()
        return
    geometry = self._get_cached_display_geometry()
    size = (
        max(1, round(image.width * self.view_scale)),
        max(1, round(image.height * self.view_scale)),
    )
    overlay_scale = self.view_scale / parameter_scale(image, self.settings)
    ordered = self._ordered_entries_reading_order()
    index_by_id = {id(entry): index for index, entry in enumerate(ordered)}
    from .compat import font_inventory_scope
    with font_inventory_scope(), wordlist_render_scope(), candidate_render_scope():
        for entry in added:
            if id(entry) in self._entry_visuals:
                continue
            self._draw_entry_overlay(
                entry, index_by_id.get(id(entry), 0), geometry, size, overlay_scale,
                processing_readonly=False,
            )
    self._refresh_entry_index_labels()
    self._apply_current_appearance(self.canvas)
    if self.cursor_canvas_xy is not None:
        self.draw_cursor_guides(*self.cursor_canvas_xy)
    else:
        self._set_idle_cursor_status()

def _confidence_bg(self, deps: MainEntryActionsDeps, confidence: float | None) -> str:
    if confidence is None:
        return "#eeeeee"
    if confidence >= 0.95:
        return "#c8e6c9"
    if confidence >= 0.90:
        return "#e8f5c8"
    if confidence >= 0.80:
        return "#fff3bf"
    if confidence >= 0.65:
        return "#ffe0b2"
    return "#ffcdd2"

def _style_entry_editor(self, deps: MainEntryActionsDeps, widget: tk.Entry | VerticalWordText, entry: WordEntry, displayed_word: str | None = None
) -> None:
    """Style a main-view headword editor by wordslist membership.

    Membership is intentionally encoded only by the outer border:
    words present in wordslist.txt keep the normal thin neutral border,
    while missing words receive a conspicuous red outline.  The optional
    ``displayed_word`` lets KeyRelease refresh the border before FocusOut
    commits the edit back to ``entry.word``.
    """
    VerticalWordText = deps.VerticalWordText
    tk = deps.tk
    bg, border, thickness = self._entry_overlay_style(entry, displayed_word)
    options = {
        "bg": bg,
        "highlightthickness": thickness,
        "highlightbackground": border,
        "highlightcolor": border,
    }
    if isinstance(widget, VerticalWordText):
        options["insertbackground"] = "#111111"
    else:
        options["disabledbackground"] = bg
    widget.configure(**options)
    # Sequence labels use a fixed light-gray background with black text so
    # row numbering stays visually stable regardless of marker/OCR colours.
    record = self.__dict__.get("_entry_visuals", {}).get(id(entry))
    index_control = record.get("index_widget") if record else None
    if index_control is not None:
        try:
            index_control.configure(bg="#e6e6e6", fg="#000000")
        except tk.TclError:
            pass
    delete_control = record.get("delete_widget") if record else None
    if delete_control is not None:
        try:
            delete_control.configure(
                bg="#9d042f", fg="#ffffff",
                activebackground="#9d042f", activeforeground="#ffffff",
            )
        except tk.TclError:
            pass

_wordlist_render_state = ContextVar("wordlist_render_state", default=None)


@contextmanager
def wordlist_render_scope():
    """One synchronous entry render only; never retain a filesystem cache."""
    token = _wordlist_render_state.set({})
    try:
        yield
    finally:
        _wordlist_render_state.reset(token)


def _entry_overlay_style(self, deps: MainEntryActionsDeps, entry: WordEntry, displayed_word: str | None = None,
) -> tuple[str, str, int]:
    """Return the shared editor background and membership border."""
    resolve_wordslist_path = deps.resolve_wordslist_path
    word = entry.word if displayed_word is None else displayed_word
    in_wordlist = bool(word and word in self._project_words)
    bg = (
        self._confidence_bg(entry.confidence)
        if self._main_ocr_review_option_enabled("review_main_show_ocr_background")
        else self.settings.main_entry_default_color
    )
    project = getattr(self, "project", None)
    wordslist_exists = bool(getattr(self, "_project_words", set())) if project is None else False
    if project is not None:
        state = _wordlist_render_state.get()
        key = (id(self), project.root, self.settings.wordslist_path)
        if state is not None and key in state:
            wordslist_exists = state[key]
        else:
            try:
                wordslist_exists = resolve_wordslist_path(
                    project.root, self.settings.wordslist_path
                ).is_file()
            except OSError:
                # Do not cache transient failures within the render.
                wordslist_exists = False
            else:
                if state is not None:
                    state[key] = wordslist_exists
    if not wordslist_exists:
        border = "#c7c7c7"
        thickness = 1
    elif in_wordlist:
        border = "#b0b0b0"
        thickness = 1
    else:
        border = "#d32f2f"
        thickness = 2
    return bg, border, thickness

_candidate_render_indexes = ContextVar("candidate_render_indexes", default=None)


@contextmanager
def candidate_render_scope():
    """Index candidate IDs for one synchronous render, never across edits/pages."""
    token = _candidate_render_indexes.set({})
    try:
        yield
    finally:
        _candidate_render_indexes.reset(token)


def _candidate_for_entry(self, deps: MainEntryActionsDeps, entry: WordEntry) -> dict | None:
    """Find the OCR review candidate corresponding to a visible headword row."""
    from ..proofreading.text_helpers import (
        candidate_source_xy, candidate_y_index, candidates_in_y_range,
    )
    candidates = self.ocr_review_candidates
    state = _candidate_render_indexes.get()
    if entry.candidate_id:
        if state is None or not isinstance(candidates, list):
            index = None
        else:
            key = id(candidates)
            if key not in state:
                # Preserve the first exact match even for duplicate IDs.
                # Unexpected records retain the historical lookup path.
                index = {}
                for candidate in candidates:
                    if not isinstance(candidate, dict):
                        index = None
                        break
                    index.setdefault(str(candidate.get("candidate_id", "")), candidate)
                state[key] = (candidates, index)
            index = state[key][1]
        if index is not None:
            match = index.get(entry.candidate_id)
            if match is not None:
                return match if candidate_source_xy(match, default_x=entry.x, default_y=entry.y) is not None else None
        else:
            for candidate in candidates:
                if isinstance(candidate, dict) and str(candidate.get("candidate_id", "")) == entry.candidate_id:
                    return candidate if candidate_source_xy(candidate, default_x=entry.x, default_y=entry.y) is not None else None
    tolerance = max(6, round(self._quick_geometry_value("character_height") * 0.55))
    nearby = candidates
    if state is not None and type(entry.y) is int and type(entry.x) is int:
        key = ("nearby", id(candidates))
        if key not in state:
            state[key] = (candidates, candidate_y_index(candidates))
        index = state[key][1]
        if index is not None:
            nearby = candidates_in_y_range(index, entry.y, tolerance)
    best = None
    best_score = float("inf")
    for candidate in nearby:
        xy = candidate_source_xy(candidate, default_x=entry.x, default_y=entry.y)
        if xy is None:
            continue
        dx, dy = abs(xy[0] - entry.x), abs(xy[1] - entry.y)
        if dx <= 20 and dy <= tolerance:
            score = dy + dx * 0.1
            if best is None or score < best_score:
                best, best_score = candidate, score
    return best

def _short_ocr_menu_word(deps: MainEntryActionsDeps, word: str, limit: int = 12) -> str:
    word = str(word).strip()
    return word if len(word) <= limit else word[: max(1, limit - 1)] + "…"

def _fill_main_entry_from_ocr(self, deps: MainEntryActionsDeps, entry: WordEntry, editor: tk.Entry | VerticalWordText, candidate: dict,
    engine: str, word: str, menu_button: tk.Menubutton | None = None,
) -> None:
    """Fill one main-page editor from a compact OCR choice and persist it."""
    if not self._claim_page_for_manual_edit():
        return
    word = str(word).strip()
    if not word:
        return
    side = candidate.get(engine, {}) if engine in {"paddle", "tesseract", "lens"} else {}
    confidence = side.get("confidence") if isinstance(side, dict) else None
    try:
        entry.confidence = float(confidence) if confidence is not None else entry.confidence
    except (TypeError, ValueError):
        pass
    entry.word = word
    entry.ocr_source = engine
    entry.final_engine = engine
    entry.manually_selected = True
    cid = str(candidate.get("candidate_id", ""))
    if cid:
        entry.candidate_id = cid
    candidate["word"] = word
    candidate["final_engine"] = engine
    candidate["selected"] = True
    candidate["decision_reason"] = "main_view_ocr_choice"
    issues = list(candidate.get("issue_types", []) or [])
    if "MANUAL_OVERRIDE" not in issues:
        issues.append("MANUAL_OVERRIDE")
    candidate["issue_types"] = issues
    entry.issue_type = ",".join(str(item) for item in issues)
    editor.delete(0, "end")
    editor.insert(0, word)
    editor.icursor("end")
    self._style_entry_editor(editor, entry, word)
    # Keep every main-page OCR selector the same compact width.
    # The selected OCR word belongs in the editor, not on the selector button.
    self._write_manual_override(candidate, selected=True, word=word, engine=engine)
    self.save_pdic(silent=True)
    editor.focus_set()
    self.status_var.set(f"已填入 OCR 结果：{word}")

def _create_main_ocr_menu(self, deps: MainEntryActionsDeps, entry: WordEntry, editor: tk.Entry | VerticalWordText, candidate: dict | None,
) -> tk.Menubutton | None:
    """Create a compact OCR-result selector displayed beside a main editor."""
    tk = deps.tk
    _candidate_choice_rows = deps._candidate_choice_rows
    _has_distinct_ocr_alternatives = deps._has_distinct_ocr_alternatives
    rows = _candidate_choice_rows(candidate)
    if not _has_distinct_ocr_alternatives(candidate) or not rows:
        return None
    button = tk.Menubutton(
        self.canvas, text="OCR ▾",
        relief="groove", bd=1, padx=2, pady=0,
        bg="#f5f5f5", activebackground="#e8e8e8",
        font=("TkDefaultFont", 8), cursor="hand2",
    )
    menu = tk.Menu(button, tearoff=False)
    self._apply_current_appearance(menu)
    final_separator_added = False
    for engine, label, word, confidence, is_final in rows:
        if is_final and not final_separator_added:
            menu.add_separator()
            final_separator_added = True
        suffix = f"  ({confidence:.2f})" if confidence is not None else ""
        menu.add_command(
            label=f"{label}: {word}{suffix}",
            command=lambda e=engine, w=word, b=button, c=candidate: self._fill_main_entry_from_ocr(
                entry, editor, c, e, w, b
            ),
        )
    button.configure(menu=menu)
    return button

def update_entry(self, deps: MainEntryActionsDeps, entry: WordEntry, widget: tk.Entry | VerticalWordText) -> None:
    tk = deps.tk
    new_word = widget.get().strip()
    staged_revert = False
    if new_word == entry.word and getattr(widget, "_pc_main_stage_token", None) is not None:
        from ..proofreading.main_editor_sync import has_staged_main_word
        try:
            staged_revert = has_staged_main_word(self, widget, entry)
        except (tk.TclError, RuntimeError):
            self.status_var.set("校对窗口文字暂不可读取；两边的输入仍保留。")
            return
    if new_word != entry.word or staged_revert:
        if not self._claim_page_for_manual_edit():
            try:
                widget.configure(state="normal")
                widget.delete(0, "end"); widget.insert(0, entry.word)
                if self._foreground_batch_state(self.current_index) == "processing":
                    widget.configure(state="disabled")
            except tk.TclError:
                pass
            return
        # Modeless proofreading owns a paired PDIC+simplified R3 commit.
        # Updating Entry.word here on FocusOut would make ReviewWindow's
        # pre-commit disk/Entry snapshot fail before the save can start.
        # Transfer the actual main Tk input to its same-Entry review editor,
        # but leave the original Entry/PDIC unmodified until that commit.
        review = getattr(self, "review_window", None)
        active_review = False
        if review is not None:
            try:
                active_review = bool(review.winfo_exists())
            except (AttributeError, tk.TclError, RuntimeError):
                self.status_var.set("校对窗口状态暂不可确认；主窗口文字仍保留，请重试保存。")
                return
        if active_review and getattr(review, "_filter_rows_active", False):
            if (
                getattr(review, "_filter_save_running", False)
                or getattr(review, "_filter_pending_changes", None)
                or getattr(review, "_filter_save_uncertain_pages", None)
                or getattr(review, "_filter_save_launch_failed", False)
            ):
                self.status_var.set(
                    "筛选校对的 PDIC 保存尚未确认；主窗口新文字仍保留在输入框，请先完成筛选保存。"
                )
                return
        elif (
            active_review and getattr(review, "_rendered_page_stem", "")
            == getattr(getattr(self, "current_page", None), "stem", None)
        ):
            from ..proofreading.main_editor_sync import bridge_main_canvas_text_into_review
            try:
                staged = bridge_main_canvas_text_into_review(review)
            except RuntimeError:
                self.status_var.set(
                    "主窗口与校对窗口的文字存在冲突或词条绑定已变化；"
                    "两边输入均未清除，请核对后保存。"
                )
                return
            if staged:
                self._style_entry_editor(widget, entry, new_word)
                self.status_var.set(
                    "主窗口修改已暂存至校对窗口，尚未写入磁盘；请点击保存或等待自动保存。"
                )
            # A zero staged count can mean a stale Review preview was ignored,
            # not that the main editor has permission to change the model.
            # The ordinary ReviewWindow remains the sole paired save owner.
            return
        entry.word = new_word
        # Manual text edits invalidate the OCR confidence for the word itself.
        entry.confidence = None
        entry.ocr_source = "manual"
        entry.final_engine = "manual"
        entry.manually_selected = True
        entry.alphabetical_warning = ""
        if entry.candidate_id:
            cand = self.get_review_candidate(entry.candidate_id)
            if cand is not None:
                cand["word"] = new_word; cand["selected"] = True; cand["final_engine"] = "manual"
                self._write_manual_override(cand, selected=True, word=new_word, engine="manual")
    self._style_entry_editor(widget, entry)

def focus_next(self, deps: MainEntryActionsDeps, widget: tk.Widget) -> str:
    widget.tk_focusNext().focus_set(); return "break"

def focus_previous(self, deps: MainEntryActionsDeps, widget: tk.Widget) -> str:
    widget.tk_focusPrev().focus_set(); return "break"

def _delete_aligned_simplified_entry(self, deps: MainEntryActionsDeps, entry: WordEntry) -> None:
    """Delete the simplified companion belonging to one main-page row.

    Original and simplified headwords are a one-to-one aligned pair keyed
    by the marker coordinates.  Deleting a row from the main window must
    therefore remove its simplified sidecar record too, including any
    unsaved copy currently held by an open proofreading window.
    """
    simplified_entry_key = deps.simplified_entry_key
    simplified_review_path_for_image = deps.simplified_review_path_for_image
    read_simplified_records = deps.read_simplified_records
    write_simplified_records = deps.write_simplified_records
    if not self.current_page:
        return
    stem = self.current_page.stem
    key = simplified_entry_key(entry.x, entry.y)
    # This key still belongs to a live marker, even when the two Entry
    # instances compare equal. Neither cache nor disk can separate them.
    if any(other is not entry and simplified_entry_key(other.x, other.y) == key
           for other in vars(self).get("entries", ())):
        return
    review = getattr(self, "review_window", None)
    if review is not None and getattr(review, "_rendered_page_stem", "") == stem:
        records = review._simplified_page_records(stem)
        if key in records:
            original = records.pop(key)
            was_dirty = stem in review._simplified_dirty_pages
            review._simplified_dirty_pages.add(stem)
            try:
                review._persist_simplified_page(stem)
            except Exception:
                # Never downgrade a refused protected save into a raw rewrite.
                # Restore unsaved human editor cache if the disk was untouched.
                records[key] = original
                if not was_dirty:
                    review._simplified_dirty_pages.discard(stem)
                raise
            return
    from ..proofreading.transactions import _bytes_or_absent
    from ..proofreading.simplified_review import guarded_write_records
    path = simplified_review_path_for_image(self.current_page)
    expected = _bytes_or_absent(path)
    records = read_simplified_records(path)
    if _bytes_or_absent(path) != expected:
        raise RuntimeError("R3 主窗口删除时简体人工副本发生外部修改")
    if key in records:
        records.pop(key, None)
        guarded_write_records(
            self.current_page, path, stem, records, expected,
            writer=write_simplified_records,
        )

def _delete_through_current_review(self, deps: MainEntryActionsDeps, entry: WordEntry) -> bool:
    """Route a visible same-page row to the active paired-save owner."""
    review = getattr(self, "review_window", None)
    page = getattr(self, "current_page", None)
    exists = getattr(review, "winfo_exists", None)
    if (page is None or not callable(exists)
            or getattr(review, "_filter_rows_active", False)
            or getattr(review, "_rendered_page_stem", "") not in ("", page.stem)):
        return False

    from ..proofreading.direct_review_save import current_review_rows, has_current_simplified_edit
    from ..proofreading.main_editor_sync import _editor_destroyed, _verified_preview

    try:
        if not exists():
            return False
        if review.parent is not self:
            raise RuntimeError("Review belongs to a different page owner")
        rows = current_review_rows(review)
        index = next((i for i, row in enumerate(rows) if row is entry), None)
        if index is None:
            raise RuntimeError("Review rows have not rebound to the live page")
        word = str(entry.word).strip()
        baseline = str(review._review_render_original_words.get(id(entry), entry.word))
        original = str(review.vars[index].get()).strip()
        dirty = word != baseline.strip() or original != word
        for editor, bound in getattr(self, "entry_editor_bindings", ()):
            if bound is not entry or _editor_destroyed(editor):
                continue
            shown = str(editor.get()).strip()
            preview = _verified_preview(review, editor, entry, baseline)
            dirty |= shown != word and (preview is None or shown != preview.strip())
        dirty |= has_current_simplified_edit(
            review, entry, original, str(review.simplified_vars[index].get()).strip(),
            review.simplified_actual_values[index], review.simplified_manual_flags[index],
        )
        if not dirty and page.stem in review._simplified_dirty_pages:
            key = deps.simplified_entry_key(entry.x, entry.y)
            staged = review._simplified_page_cache.get(page.stem, {}).get(key)
            if isinstance(staged, dict) and staged.get("manual"):
                saved = deps.read_simplified_records(deps.simplified_review_path_for_image(page))
                dirty = staged != saved.get(key)
    except (AttributeError, IndexError, deps.tk.TclError, OSError, TypeError, ValueError, RuntimeError):
        self.status_var.set("校对词条尚未确认；未删除，请等校对窗口刷新后重试。")
        return True
    if dirty:
        self.status_var.set("该词条有未保存的文字；未删除，请先保存文字后再删除。")
        return True
    # The existing Review transaction merges surviving editor drafts, writes
    # PDIC + simplified together, then hands the committed rows to both views.
    review.delete_review_entry(index)
    return True


def delete_entry(self, deps: MainEntryActionsDeps, entry: WordEntry) -> str:
    tk = deps.tk
    if not any(other is entry for other in self.entries):
        return "break"
    if block_line_edit_if_locked(self, "删除词条画线"):
        return "break"
    if _delete_through_current_review(self, deps, entry):
        return "break"
    if not self._claim_page_for_manual_edit():
        return "break"
    self._sync_entry_editor_texts()
    for index, other in enumerate(self.entries):
        if other is entry:
            self._delete_aligned_simplified_entry(entry)
            del self.entries[index]
            break
    else:
        # A queued callback no longer owns a marker in the visible page.
        return "break"
    self.redraw()
    review = getattr(self, "review_window", None)
    if review is not None and getattr(review, "_rendered_page_stem", "") == (self.current_page.stem if self.current_page else ""):
        try:
            review.render_rows()
        except tk.TclError:
            pass
    return "break"

