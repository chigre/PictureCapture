from __future__ import annotations

"""Batch OCR UI orchestration for pages with existing PDIC markers.

The detection controller retains its stable public method and live global
patchpoints. This owner handles scope selection, user confirmation, pending
editor flush, worker scheduling and completion UI. Actual page decoding,
OCR and OCRed/PDIC publication remain in ocr.batch_existing_entries.
"""

from dataclasses import replace
from typing import Any, Callable, Mapping
from tkinter import TclError

from ..runtime.environment import casefold_lookup_scope
from ..io.formats import count_pdic_entries, read_pdic as _canonical_read_pdic
from .batch_ocr_completion import complete_existing_pdic_batch


def run_existing_pdic_batch(
    app: Any,
    *,
    dependencies: Callable[[], Mapping[str, Any]],
) -> None:
    """Run the original batch OCR action with live controller dependencies."""
    if not app.project or app._batch_active:
        return
    if not app._guard_transformed_geometry("批量 OCR"):
        return
    project = app.project
    page_index = getattr(app, "current_index", -1)
    images = tuple(project.images)
    project_root = project.root

    def source_session_changed() -> bool:
        return (app.project is not project or tuple(project.images) != images
                or project.root != project_root
                or getattr(app, "current_index", -1) != page_index
                or app._batch_active
                or getattr(app, "_batch_finishing", False)
                or getattr(app, "_project_switch_committing", False)
                or getattr(app, "_batch_reload_required_page", None) is not None
                or getattr(app, "_pending_page_index", None) is not None)

    if source_session_changed():
        app.status_var.set("页面或后台任务尚未确认，请完成后再启动批量 OCR。")
        return
    guard = getattr(app, "guard", None)
    if callable(guard) and not guard():
        return
    current = dependencies()

    def eligible(path):
        reader = current["read_pdic"]
        # Preserve live injected readers for legacy controller adapters.
        return bool(count_pdic_entries(path) if reader is _canonical_read_pdic else reader(path))

    # Case-insensitive legacy sidecar lookup can otherwise enumerate the
    # same large directory for each missing or differently-cased PDIC.
    # Scope the inventory to this read-only pass; never keep it over a dialog
    # or reuse it for publication.
    with casefold_lookup_scope({}):
        indices = [
            i
            for i, page in enumerate(images)
            if (eligible(current["pdic_path"](page))
                or (i == page_index and getattr(app, "entries", ())))
        ]
    if not indices:
        app.status_var.set("没有含 PDIC 词条的页面可执行批量 OCR")
        return
    if not current["messagebox"].askyesno(
        "批量 OCR",
        f"将对 {len(indices)} 个已有 PDIC 的页面执行 OCR。\n\n"
        "处理期间可暂停或停止；当前页会先完整处理并保存。继续？",
        parent=app,
    ):
        return
    # A nested native confirmation dialog can pump the Tk event loop. Do not
    # commit the new project's editor if the original project was replaced.
    if app.project is not project:
        return

    if source_session_changed():
        app.status_var.set("批量 OCR 确认期间页面或后台任务状态已变化，请重新启动。")
        return

    # The modeless review editor may own newer text than the main canvas.
    # Use the normal save owner, never synchronize stale canvas widgets first.
    if callable(getattr(app, "save_pdic", None)):
        try:
            flush = getattr(app, "_flush_deferred_page_save", None)
            if callable(flush):
                flush()
            app.save_pdic(silent=True, sync_editors=True)
        except (OSError, RuntimeError, ValueError, TclError) as exc:
            app.status_var.set(f"批量 OCR 启动前保存失败，已取消：{exc}")
            return
    if source_session_changed():
        app.status_var.set("批量 OCR 保存期间页面已切换，请重新启动。")
        return
    # The save can remove the final marker from an eligible page. Never run
    # an empty or stale pre-confirmation work item; do not add unconfirmed pages.
    with casefold_lookup_scope({}):
        indices = [i for i in indices
                   if eligible(current["pdic_path"](images[i]))]
    if not indices:
        app.status_var.set("没有含 PDIC 词条的页面可执行批量 OCR")
        return
    settings = replace(app.settings)
    rules = current["load_replace_rules"](
        current["replace_rules_path"](project_root)
    )
    pages_info = {i: app.pages_tuple(i) for i in indices}

    def worker(index: int, _position: int, _total: int):
        live = dependencies()
        return live["process_existing_pdic_page"](
            images[index], index, project_root,
            settings, rules, pages_info[index],
            deps={
                "read_pdic": live["read_pdic"],
                "pdic_path": live["pdic_path"],
                "Image": live["Image"],
                "normalize_page_rgb": live["normalize_page_rgb"],
                "effective_page_settings": live["effective_page_settings"],
                "page_template_analysis_image": live["page_template_analysis_image"],
                "read_page_sections": live["read_page_sections"],
                "sort_entries_reading_order": live["sort_entries_reading_order"],
                "derive_geometry": live["derive_geometry"],
                "ocr_entries": live["ocr_entries"],
                "qt_root": live["qt_root"],
                "export_ocred": live["export_ocred"],
                "write_pdic": live["write_pdic"],
            },
        )

    def done(completed, total_pages, stopped, results, error):
        return complete_existing_pdic_batch(
            app,
            project=project,
            completed=completed,
            total_pages=total_pages,
            stopped=stopped,
            results=results,
            error=error,
        )

    if source_session_changed():
        app.status_var.set("批量 OCR 准备期间页面已变化，请重新启动。")
        return
    # Experimental CPU-only page scheduling. Unset by default; the same
    # foreground ownership and stop/drain protocol serves both paths.
    from ..ocr.batch_cpu_pool import plan_cpu_batch, cpu_batch_ocr_page_job
    parallel_start = getattr(app, "_start_parallel_batch_task", None)
    routes = plan_cpu_batch(images, indices, project_root, settings, current) if callable(parallel_start) else None
    if routes is not None:
        from ..runtime.resource_budget import tesseract_batch_workers
        workers = tesseract_batch_workers(len(indices))
        # Keep the isolated one-worker route when the budget disallows
        # concurrency: it still enforces native thread limits and never
        # mutates the parent GUI environment.
        return parallel_start(
            "批量 OCR", indices, cpu_batch_ocr_page_job,
            lambda i, _position, _total: (
                routes[i], i, project_root, settings, rules, pages_info[i],
            ),
            on_done=done, item_label=lambda i: images[i].name, max_workers=workers,
            foreground_page_edit=True, allow_pdic_edits=True,
            respect_cpu_workers=True, isolate_worker=True,
        )
    app._start_batch_task(
        "批量 OCR",
        indices,
        worker,
        done,
        item_label=lambda i: images[i].name,
        foreground_page_edit=True, allow_pdic_edits=True,
    )
