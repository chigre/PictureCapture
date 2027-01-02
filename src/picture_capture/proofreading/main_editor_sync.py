"""Keep main-canvas PDIC editors coherent with edits made in proofreading.

Main canvas widgets and ReviewWindow rows edit the same Entry objects, but
Tk widgets keep their own text buffers. An old canvas widget can otherwise
write its stale text back on FocusOut or at the next autosave, including after
section-aware proofreading has saved correctly.
"""
from __future__ import annotations

import tkinter as tk
from typing import Any

from .focused_crop_source_fingerprint import _source_page_index
from .focused_visible_owner import unique_canvas_source_entries
from .save_notices import ReviewEditorTextConflict


def _editor_destroyed(widget) -> bool:
    """Ignore only widgets known to have been destroyed, not unreadable live input."""
    exists = getattr(widget, "winfo_exists", None)
    if not callable(exists):
        return False
    try:
        return not bool(exists())
    except (tk.TclError, RuntimeError):
        return False


def _verified_preview(review, widget, entry, base: str) -> str | None:
    token = getattr(review, "_pc_preview_token", None)
    stamp = getattr(widget, "_pc_review_preview", None)
    if token is not None and stamp is not None and stamp[:3] == (token, id(entry), base):
        return stamp[3]
    return None


def _mark_preview(review, widget, entry, base: str, text: str) -> None:
    token = getattr(review, "_pc_preview_token", None)
    if token is None:
        token = review._pc_preview_token = object()
    # Store no reference to ReviewWindow, Entry or Tk variable on the widget.
    widget._pc_review_preview = (token, id(entry), base, text)


def _main_stage_key(widget, entry, base: str, text: str):
    return (getattr(widget, "_pc_main_stage_token", None), id(entry),
            base, str(entry.word), text)


def _owns_main_stage(var, widget, entry, base: str, text: str) -> bool:
    return getattr(var, "_pc_main_stage", None) == _main_stage_key(widget, entry, base, text)


def has_staged_main_word(app, widget, entry) -> bool:
    """Allow FocusOut to undo this widget's own staging back to the model."""
    review = getattr(app, "review_window", None)
    page = getattr(app, "current_page", None)
    if (review is None or page is None or _editor_destroyed(review)
            or getattr(review, "_filter_rows_active", False)
            or getattr(review, "_rendered_page_stem", None) != page.stem):
        return False
    base = str(getattr(review, "_review_render_original_words", {}).get(id(entry), entry.word))
    for row, var in zip(getattr(review, "row_entries", ()), getattr(review, "vars", ())):
        if row is entry:
            return _owns_main_stage(var, widget, entry, base, str(var.get()).strip())
    return False


def stage_main_only_editor_draft_for_view(app: Any) -> bool:
    """Retain manual edits before a main-only structural or viewport repaint."""
    # Tk's attribute fallback is not safe on a partially constructed shell.
    state = vars(app)
    if state.get("review_window") is not None or not state.get("entry_editor_bindings", ()):
        return True
    try:
        app._sync_entry_editor_texts()
    except RuntimeError as exc:
        app.status_var.set(str(exc))
        return False
    return True


def prepare_review_canvas_redraw(app: Any) -> bool:
    """Stage same-page main input before destroying its editor widgets."""
    review = getattr(app, "review_window", None)
    page = getattr(app, "current_page", None)
    if (review is None or page is None or getattr(review, "parent", None) is not app
            or getattr(review, "_filter_rows_active", False)
            or getattr(review, "_rendered_page_stem", None) != page.stem
            or _editor_destroyed(review) or not getattr(app, "entry_editor_bindings", ())):
        return True
    # A provisional canvas append deliberately keeps the outgoing main
    # controls alive until ordinary Review can take ownership of all rows.
    if "_pending_canvas_append" in vars(review):
        return False
    rows = tuple(getattr(review, "row_entries", ()))
    variables = tuple(getattr(review, "vars", ()))
    live = tuple(getattr(app, "entries", ()))
    # Navigation and structural edits have their own ownership boundaries.
    if (len(rows) != len(variables) or len(rows) != len(live)
            or len({id(row) for row in rows}) != len(rows)
            or {id(row) for row in rows} != {id(row) for row in live}):
        return True
    try:
        bridge_main_canvas_text_into_review(review)
    except (tk.TclError, RuntimeError, ValueError):
        review._r3_autosave_unconfirmed = True
        app.status_var.set("主界面与校对窗口文字尚未确认；保留两边编辑框，请核对后再刷新。")
        return False
    return True


def restore_review_word_previews(app: Any) -> None:
    """Restore pending ordinary review text after main canvas widgets are rebuilt."""
    review = getattr(app, "review_window", None)
    page = getattr(app, "current_page", None)
    if (review is None or page is None
            or getattr(review, "_filter_rows_active", False)
            or getattr(review, "_rendered_page_stem", None) != page.stem):
        return
    if _editor_destroyed(review):
        return
    rows = tuple(getattr(review, "row_entries", ()))
    variables = tuple(getattr(review, "vars", ()))
    live = {id(row) for row in getattr(app, "entries", ())}
    if len(rows) != len(variables) or len(rows) != len(live) or {id(row) for row in rows} != live:
        return
    baseline = getattr(review, "_review_render_original_words", {})
    bound = {id(row): (row, var) for row, var in zip(rows, variables)}
    editors = _main_editors_by_entry(tuple(getattr(app, "entry_editor_bindings", ())))
    for key, (row, var) in bound.items():
        model = str(row.word)
        if str(baseline.get(key, model)) != model:
            continue
        widgets = [widget for widget in editors.get(key, ()) if not _editor_destroyed(widget)]
        if len(widgets) != 1:
            continue
        widget = widgets[0]
        try:
            requested = str(var.get())
            current = str(widget.get())
            prior = _verified_preview(review, widget, row, model)
            # Only a clean editor or this exact widget's prior preview is ours.
            if current != requested and current in (model, prior):
                widget.delete(0, "end")
                widget.insert(0, requested)
                if str(widget.get()) == requested:
                    _mark_preview(review, widget, row, model, requested)
        except (tk.TclError, RuntimeError, ValueError):
            continue


def bind_review_word_preview(review: Any, index: int) -> None:
    """Mirror a ReviewWindow original-word edit into the live main Tk widget.

    This is ONLY a visual preview. Entry.word and the pinned PDIC source stay
    unchanged until the existing paired ReviewWindow transaction commits.
    Never take ownership of an independently edited main canvas buffer.
    """
    rows = getattr(review, "row_entries", ())
    vars = getattr(review, "vars", ())
    app = getattr(review, "parent", None)
    page = getattr(app, "current_page", None)
    project = getattr(app, "project", None)
    if (app is None or page is None or project is None
            or not 0 <= index < len(rows) or index >= len(vars)):
        return
    entry = rows[index]
    var = vars[index]
    original_word = str(entry.word)

    def on_change(*_args):
        # A real Review write, even of identical text, takes ownership.
        var._pc_main_stage = None
        if getattr(var, "_pc_preview_source", None) is not None:
            return
        if (getattr(review, "_filter_rows_active", False)
                or getattr(review, "_rendered_page_stem", None) != page.stem
                or getattr(app, "current_page", None) != page
                or getattr(app, "project", None) is not project):
            return
        current_rows = getattr(review, "row_entries", ())
        current_vars = getattr(review, "vars", ())
        live = getattr(app, "entries", ())
        base = str(getattr(review, "_review_render_original_words", {}).get(id(entry), original_word))
        if (index >= len(current_rows) or index >= len(current_vars)
                or current_rows[index] is not entry or current_vars[index] is not var
                or len(current_rows) != len(live)
                or sum(row is entry for row in live) != 1):
            return
        bindings = [
            widget for widget, owner in tuple(
                getattr(app, "entry_editor_bindings", ())
            ) if owner is entry and not _editor_destroyed(widget)
        ]
        # An absent/duplicated canvas editor is NOT permission to replace a
        # possibly newer user input or a different widget binding.
        if len(bindings) != 1:
            return
        widget = bindings[0]
        last_preview = _verified_preview(review, widget, entry, base)
        if str(entry.word) not in (base, last_preview):
            return
        requested = str(var.get())
        try:
            current = str(widget.get())
            if current == requested:
                _mark_preview(review, widget, entry, base, requested)
                return
            allowed = (str(entry.word), last_preview)
            if current not in allowed:
                app.status_var.set(
                    "主界面与校对窗口存在不同的未保存文字；两份输入均保留，"
                    "请核对后再保存。"
                )
                return
            widget.delete(0, "end")
            widget.insert(0, requested)
            if str(widget.get()) != requested:
                raise RuntimeError("main canvas preview readback differs")
        except (tk.TclError, RuntimeError, ValueError):
            app.status_var.set(
                "主窗口预览未能确认；校对输入仍保留且尚未保存，请核对后重试。"
            )
            return
        _mark_preview(review, widget, entry, base, requested)
        # This is deliberately not a save acknowledgement. Do not mask a
        # pending failure/unconfirmed status merely because the preview drew.
        prior = str(app.status_var.get())
        if not any(token in prior for token in (
            "失败", "未确认", "未完成", "冲突", "拒绝",
        )):
            app.status_var.set(
                "校对原词已在主界面同步显示，尚未保存到 PDIC。"
            )

    var.trace_add("write", on_change)


def capture_review_main_editor_witness(app: Any, rendered_entries):
    """Capture only the main widgets eligible for this ordinary Review save."""
    project = app.__dict__.get("project")
    page = app.__dict__.get("current_page")
    saved_ids = {id(entry) for entry in rendered_entries}
    captured = {}
    for editor, entry in tuple(getattr(app, "entry_editor_bindings", ())):
        if id(entry) not in saved_ids or _editor_destroyed(editor):
            continue
        try:
            value = str(editor.get())
        except (tk.TclError, RuntimeError, ValueError):
            continue
        captured[id(editor)] = (editor, entry, value)
    return project, page, captured


def reconcile_main_editors_after_review(app: Any, rendered_entries: list[Any], before=None) -> None:
    """Update saved widgets, preserving newer input during ordinary publication.

    The optional witness is captured before the ordinary Review writer runs.
    Existing explicit history restoration retains its established contract.
    """
    saved_ids = {id(entry) for entry in rendered_entries}
    if before is not None:
        project, page, captured = before
        if app.__dict__.get("project") is not project or app.__dict__.get("current_page") != page:
            raise ReviewEditorTextConflict("主界面已切换；未覆盖当前编辑框")
    conflict = False
    for editor, entry in tuple(getattr(app, "entry_editor_bindings", ())):
        if id(entry) not in saved_ids:
            continue
        if before is not None and _editor_destroyed(editor):
            continue
        expected = str(entry.word)
        try:
            existing = str(editor.get())
            if existing == expected:
                continue
            if before is not None:
                old = captured.get(id(editor))
                if old is None or old[0] is not editor or old[1] is not entry or old[2] != existing:
                    conflict = True
                    continue
            editor.delete(0, "end")
            editor.insert(0, expected)
            if before is not None and str(editor.get()) != expected:
                conflict = True
        except (tk.TclError, RuntimeError, ValueError):
            if before is not None and not _editor_destroyed(editor):
                conflict = True
    if conflict:
        raise ReviewEditorTextConflict("主界面存在新输入或未确认编辑框；未覆盖，请核对后再保存")


def _main_editors_by_entry(bindings):
    """Index the captured bindings by identity, preserving duplicates and order."""
    indexed = {}
    for editor, owner in bindings:
        indexed.setdefault(id(owner), []).append(editor)
    return indexed


def capture_focused_main_canvas_snapshot(app: Any):
    """Capture main Entry/widget ownership on Tk before a focused writer starts.

    A source XY only identifies a marker on disk, not the current editor
    revision. Keep object references transiently in the save callback; never
    serialize this snapshot or use it to infer persistent Entry identity.
    """
    index = getattr(app, "current_index", None)
    if index is None:
        return None
    try:
        page_index = _source_page_index(index)
    except (TypeError, ValueError, RuntimeError, OverflowError):
        return None
    bindings = tuple(getattr(app, "entry_editor_bindings", ()))
    editors_by_entry = _main_editors_by_entry(bindings)
    observed = {}
    for point, entry in unique_canvas_source_entries(getattr(app, "entries", ())).items():
        buffers = []
        for editor in editors_by_entry.get(id(entry), ()):
            try:
                buffers.append((editor, str(editor.get())))
            except (tk.TclError, RuntimeError):
                buffers = None
                break
        observed[point] = (entry, str(entry.word), None if buffers is None else tuple(buffers))
    return page_index, observed


def reconcile_focused_save_to_main(
    app: Any, saved_rows: list[tuple[int, int, int, str]], *, canvas_before,
) -> list[tuple[int, int]]:
    """Update a main Entry only if its pre-dispatch word and widgets are intact.

    A confirmed PDIC write is not permission to replace an independent,
    newer main-canvas human edit. Report conflicting XY for operator review;
    never rewrite a foreign widget or Entry under an aliased source point.
    """
    if canvas_before is None:
        return []
    current_index = getattr(app, "current_index", None)
    if current_index is None:
        return []
    try:
        page_owner = _source_page_index(current_index)
    except (TypeError, ValueError, RuntimeError, OverflowError):
        return []
    before_page, before_entries = canvas_before
    if before_page != page_owner:
        return []
    current_saved = {
        (x, y): word for page_index, x, y, word in saved_rows
        if int(page_index) == page_owner
    }
    if not current_saved:
        return []
    bindings = tuple(getattr(app, "entry_editor_bindings", ()))
    editors_by_entry = _main_editors_by_entry(bindings)
    confirmed = []
    conflicts = []
    for point, entry in unique_canvas_source_entries(
        getattr(app, "entries", ())
    ).items():
        word = current_saved.get(point)
        if word is None:
            continue
        before = before_entries.get(point)
        if before is None or entry is not before[0] or str(entry.word) != before[1]:
            conflicts.append(point)
            continue
        earlier_buffers = before[2]
        if earlier_buffers is None:
            conflicts.append(point)
            continue
        live_editors = editors_by_entry.get(id(entry), ())
        if len(live_editors) != len(earlier_buffers):
            conflicts.append(point)
            continue
        try:
            unchanged = all(
                editor is prior_editor
                and old_text == before[1]
                and str(editor.get()) == old_text
                for editor, (prior_editor, old_text) in zip(live_editors, earlier_buffers)
            )
        except (tk.TclError, RuntimeError):
            unchanged = False
        if not unchanged:
            conflicts.append(point)
            continue
        entry.word = word
        entry.confidence = None
        entry.ocr_source = "manual"
        entry.final_engine = "manual"
        entry.manually_selected = True
        confirmed.append(entry)
    if confirmed:
        reconcile_main_editors_after_review(app, confirmed)
    return conflicts


def _same_pdic_hash_spelling(left: str, right: str) -> bool:
    # Do not collapse arbitrary width forms or characters; only PDIC's
    # reserved delimiter already has one durable spelling by design.
    return left == right or (
        ("#" in left or "#" in right)
        and left.replace("#", "＃") == right.replace("#", "＃")
    )


def bridge_main_canvas_text_into_review(review: Any) -> int:
    """Bring current independently edited main Tk words into direct review save.

    Two live widgets may own the same Entry object without sharing their text
    buffers. Check ALL live bindings before changing any ReviewWindow var:
    divergent edits to the same word are a conflict, never a preference order.
    A clean main buffer is not a signal to overwrite the current review text.
    Historical disk/model differences are not a second editor or save authority.
    """
    app = review.parent
    page = getattr(app, "current_page", None)
    if (
        page is None
        or getattr(review, "_filter_rows_active", False)
        or getattr(review, "_rendered_page_stem", "") != page.stem
    ):
        return 0
    bindings = tuple(getattr(app, "entry_editor_bindings", ()))
    rendered = getattr(review, "_review_render_original_words", {})
    if not bindings and not rendered:
        return 0
    rows = list(review._bound_row_entries())
    vars = tuple(review.vars)
    if len(rows) != len(vars) or len({id(x) for x in rows}) != len(rows):
        raise RuntimeError("主界面与校对界面词条绑定不同步；请核对并重新打开校对页")
    active = {id(row) for row in getattr(app, "entries", ())}
    if any(id(row) not in active for row in rows):
        raise RuntimeError("校对界面词条已失效；请先核对并刷新校对页面")
    by_id = {id(entry): (entry, var) for entry, var in zip(rows, vars)}
    changes = {}
    stale_preview = False
    for editor, entry in bindings:
        if id(entry) not in active:
            continue
        try:
            text = str(editor.get()).strip()
        except (tk.TclError, RuntimeError) as exc:
            if _editor_destroyed(editor):
                continue
            raise RuntimeError("主界面编辑框暂不可读取；修改未保存，请重试") from exc
        old = str(entry.word).strip()
        raw_base = str(rendered.get(id(entry), entry.word))
        base = raw_base.strip()
        owner = by_id.get(id(entry))
        clean_main = _same_pdic_hash_spelling(text, old) or _same_pdic_hash_spelling(text, base)
        if owner is None:
            if clean_main:
                continue
            raise RuntimeError("主窗口有新文字，但校对行来源尚未就绪；请核对校对页面后重试")
        var = owner[1]
        if clean_main and getattr(var, "_pc_main_stage", None) is None:
            continue
        review_text = str(var.get()).strip()
        same_main_stage = _owns_main_stage(var, editor, entry, raw_base, review_text)
        if clean_main and not same_main_stage:
            continue
        preview = _verified_preview(review, editor, entry, raw_base)
        if preview is not None and text == preview.strip() and text != review_text:
            # A delayed preview is not an independent main-window edit.
            stale_preview = True
            continue
        prior = changes.get(id(entry))
        if prior is not None and not _same_pdic_hash_spelling(prior[1], text):
            raise ReviewEditorTextConflict("主窗口同一词条有多个不同编辑框内容；请核对后保存")
        review_was_clean = _same_pdic_hash_spelling(review_text, old) or _same_pdic_hash_spelling(review_text, base)
        if not review_was_clean and not same_main_stage and review_text != text:
            # PDIC reserves ASCII '#', so the durable headword spelling uses
            # '＃'. Two independent editors with exactly that spelling
            # difference have the same result on disk; keep their buffers
            # as-is until publication rather than vetoing an ordinary Save.
            if _same_pdic_hash_spelling(text, review_text):
                continue
            raise ReviewEditorTextConflict("主界面与校对界面同时修改同一词条且内容不同；均已保留，请选择最终文字后保存")
        changes[id(entry)] = (var, text, editor, entry, raw_base)
    # Reuse the existing repaint baseline only to distinguish unchanged
    # widgets from edits made to the live model (e.g. a candidate selection).
    # It is never a disk/source proof or a reason to refuse ordinary Save.
    model_changed = False
    for entry, var in zip(rows, vars):
        key = id(entry)
        word = str(entry.word).strip()
        base = str(rendered.get(key, word)).strip()
        if word != base:
            model_changed = True
            if key not in changes and str(var.get()).strip() == base:
                changes[key] = (var, word, None, entry, str(rendered.get(key, entry.word)))
    for var, text, editor, entry, base in changes.values():
        if str(var.get()).strip() != text:
            var.set(text)
            if (editor is not None and text not in (str(entry.word).strip(), base.strip())
                    and str(var.get()).strip() == text):
                if getattr(editor, "_pc_main_stage_token", None) is None:
                    editor._pc_main_stage_token = object()
                var._pc_main_stage = _main_stage_key(editor, entry, base, text)
    if model_changed and hasattr(review, "_simplified_dirty_pages"):
        review._simplified_dirty_pages.add(page.stem)
    if stale_preview:
        # Only after every live editor has passed conflict validation, repair
        # stale displays even when there is no dirty word left to write.
        restore_review_word_previews(app)
    return len(changes)

def commit_proofread_entries(review: Any) -> bool:
    """Stage current human text for layout changes without discarding either editor."""
    app = review.parent
    from .transactions import _recovery_path, _marker_present
    page = getattr(review.parent, "current_page", None)
    if page is not None and _marker_present(_recovery_path(page)):
        raise RuntimeError("Unresolved file transaction")
    bound = list(review._bound_row_entries())
    if len(bound) != len(review.vars):
        raise RuntimeError("校对编辑行数已变化")
    live_ids = {id(entry) for entry in review.parent.entries}
    if any(id(entry) not in live_ids for entry in bound):
        raise RuntimeError("校对行正在刷新")
    # Appearance changes used to overwrite a distinct Main draft before
    # ordinary Save could detect it. Use the very same live-editor bridge
    # as direct review publication, before mutating the model or repainting.
    try:
        bridge_main_canvas_text_into_review(review)
    except ReviewEditorTextConflict as exc:
        status = getattr(app, "status_var", None)
        if status is not None:
            status.set(f"校对显示调整暂缓：{exc}")
        return False
    before = capture_review_main_editor_witness(app, bound)
    stem = getattr(review, "_rendered_page_stem", "")
    review._capture_simplified_edits(stem)
    from .typed_word_save import note_typed_word
    for entry, variable in zip(bound, review.vars):
        new = variable.get().strip()
        if new != entry.word:
            # The later canonical Save sees an already updated Entry;
            # preserve the actual old word now, not a synthesized OCR guess.
            note_typed_word(app, entry, new)
            entry.word = new
            if stem and hasattr(review, "_simplified_dirty_pages"):
                review._simplified_dirty_pages.add(stem)
    try:
        reconcile_main_editors_after_review(app, bound, before=before)
    except ReviewEditorTextConflict as exc:
        status = getattr(app, "status_var", None)
        if status is not None:
            status.set(f"校对显示调整暂缓：{exc}")
        return False
    return True


def bind_main_word_preview(app, editor, entry) -> None:
    """Coalesce native edits into one row preview; leave disk ownership to Review."""
    if not isinstance(editor, (tk.Entry, tk.Text)):
        return
    project = getattr(app, "project", None)
    page = getattr(app, "current_page", None)
    if project is None or page is None:
        return
    pending = None

    def publish(review, rows, variables, index, var, prior):
        nonlocal pending
        pending = None
        if (getattr(app, "review_window", None) is not review or review.parent is not app
                or getattr(app, "_batch_active", False)
                or app.project is not project or app.current_page != page
                or getattr(review, "_filter_rows_active", False)
                or getattr(review, "_rendered_page_stem", "") != page.stem
                or _editor_destroyed(review) or _editor_destroyed(editor)
                or review.row_entries is not rows or review.vars is not variables
                or len(rows) != len(variables) or len(rows) != len(app.entries)
                or index >= len(rows) or rows[index] is not entry or variables[index] is not var
                or sum(row is entry for row in app.entries) != 1
                or [w for w, row in app.entry_editor_bindings if row is entry] != [editor]):
            return
        base = str(getattr(review, "_review_render_original_words", {}).get(id(entry), entry.word))
        current = str(var.get()).strip()
        requested = str(editor.get()).strip()
        if (current != prior or base != str(entry.word) or requested == current
                or requested == _verified_preview(review, editor, entry, base)
                or (current != base.strip()
                    and not _owns_main_stage(var, editor, entry, base, current))):
            return
        editor._pc_main_stage_token = getattr(editor, "_pc_main_stage_token", None) or object()
        var._pc_preview_source = editor
        try:
            var.set(requested)
        finally:
            var._pc_preview_source = None
        if str(var.get()).strip() == requested:
            var._pc_main_stage = _main_stage_key(editor, entry, base, requested)

    def changed(*_):
        nonlocal pending
        review = getattr(app, "review_window", None)
        if (pending is not None or review is None
                or getattr(app, "_batch_active", False) or editor.focus_get() is not editor):
            return
        rows = getattr(review, "row_entries", ())
        variables = getattr(review, "vars", ())
        matches = [i for i, row in enumerate(rows) if row is entry]
        if len(matches) == 1 and matches[0] < len(variables):
            index = matches[0]
            var = variables[index]
            pending = editor.after_idle(publish, review, rows, variables, index, var, str(var.get()).strip())

    if isinstance(editor, tk.Text):
        editor.edit_modified(False)

        def modified(_event):
            if editor.edit_modified():
                editor.edit_modified(False)
                changed()

        editor.bind("<<Modified>>", modified, add="+")
    else:
        variable = tk.StringVar(editor, value=editor.get())
        editor.configure(textvariable=variable)
        token = variable.trace_add("write", changed)

    def release(_event):
        if pending is not None:
            editor.after_cancel(pending)
        if not isinstance(editor, tk.Text):
            variable.trace_remove("write", token)

    editor.bind("<Destroy>", release, add="+")
