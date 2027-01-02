"""Current-page OCR batch, source-pixel PDIC/OCRed write and UI completion.

Only the existing batch worker performs OCR/file IO; GUI updates stay in the
existing batch dispatcher callback on the Tk main thread.
"""
from __future__ import annotations

from ..preprocess.page_pixels import normalize_owned_decoder_rgb
from ..ocr_channel import resolve_ocr_channel_plan
from typing import Any
from tkinter import TclError

from ..ocr.batch_existing_entries import _source_image_sha256, _verify_pdic_serialized_rows
from ..ocr.batch_publication import publish_existing_pdic_ocr
from ..ocr.text_io import render_ocred_bytes
from ..persistence.project_storage import page_sections_read_path_for_image


def _optional_bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _file_version(path):
    info = path.stat()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def ocr_current(self, *, deps: dict[str, Any]) -> None:
    replace = deps["replace"]
    replace_rules_path = deps["replace_rules_path"]
    qt_root = deps["qt_root"]
    OCR_ENGINE_LABELS = deps["OCR_ENGINE_LABELS"]
    load_replace_rules = deps["load_replace_rules"]
    Image = deps["Image"]
    normalize_page_rgb = deps["normalize_page_rgb"]
    ocr_entries = deps["ocr_entries"]
    export_ocred = deps["export_ocred"]
    write_pdic = deps["write_pdic"]
    pdic_path = deps["pdic_path"]
    """Backward-compatible current-page OCR, executed off the Tk thread."""
    if self._batch_active:
        self.status_var.set("后台画线任务运行中，暂不启动前台 OCR；可进行人工文本校对。")
        return
    if not self.guard() or not self.entries:
        return
    if not self._guard_transformed_geometry("OCR"):
        return

    project = self.project
    page = self.current_page
    page_index = int(self.current_index)
    # Commit existing editor changes before freezing the inference input.
    # Do not let a pending async navigation replace the page during OCR.
    try:
        self._flush_deferred_page_save()
        self.save_pdic(silent=True)
        if self.project is not project or self.current_page != page or self.current_index != page_index:
            raise RuntimeError("OCR source session changed during save")
        self._pending_page_index = None
        self._invalidate_ui_worker("page-load")
        pdic_file = pdic_path(page)
        source_pdic = _optional_bytes(pdic_file)
        source_version = _file_version(page)
        section_path = page_sections_read_path_for_image(page)
        source_sections = _optional_bytes(section_path)
        ocred_path = qt_root(project.root) / f"{page.stem}.OCRed"
        source_ocred = _optional_bytes(ocred_path)
    except (OSError, RuntimeError, ValueError, TclError):
        self.status_var.set("当前页 OCR 启动前保存或来源核验失败，已取消识别。")
        return
    settings = replace(self.settings)
    ordered_entries = [replace(entry) for entry in self._ordered_entries_reading_order()]
    page_sections = list(self.page_sections)
    pages_meta = self.pages_tuple(page_index)
    rules_path = replace_rules_path(project.root)
    plan = resolve_ocr_channel_plan(settings)
    labels = {"paddle": "PaddleOCR", "tesseract": "Tesseract", "lens": "Google Lens"}
    # Report the configured shared channel, not the old single-engine fallback.
    # An enabled conditional engine may not have been invoked on this page.
    engine_name = "共享通道（" + " / ".join(labels.get(name, name) for name in plan.enabled_engines) + "）"

    def worker(_item, _position: int, _total: int):
        source_hash = _source_image_sha256(page)

        def verify_context():
            if _file_version(page) != source_version or _source_image_sha256(page) != source_hash:
                raise RuntimeError("当前页 OCR 期间原图已变化，拒绝发布过期结果")
            if (page_sections_read_path_for_image(page) != section_path
                    or _optional_bytes(section_path) != source_sections):
                raise RuntimeError("当前页 OCR 期间 SECTION 已变化，拒绝发布过期结果")

        verify_context()
        rules = load_replace_rules(rules_path)
        with Image.open(page) as opened:
            image = normalize_owned_decoder_rgb(opened, normalize_page_rgb)
        try:
            verify_context()
            coordinates = [(entry.x, entry.y) for entry in ordered_entries]
            texts = list(ocr_entries(
                image, ordered_entries, settings, rules,
                profile_page_index=page_index, page_sections=page_sections,
            ))
            if len(texts) != len(ordered_entries) or coordinates != [
                (entry.x, entry.y) for entry in ordered_entries
            ]:
                raise RuntimeError("当前页 OCR 结果数量或原图坐标不匹配，拒绝保存")
            for entry, text in zip(ordered_entries, texts):
                entry.word = text
            intended = [replace(entry) for entry in ordered_entries]
            ocred_bytes = render_ocred_bytes(texts)
            publish_existing_pdic_ocr(
                ocred_path, pdic_file, list(texts), ordered_entries, image.width, pages_meta,
                export_ocred=export_ocred, write_pdic=write_pdic,
                expected_pdic_bytes=source_pdic,
                expected_ocred_bytes=source_ocred,
                expected_exported_ocred_bytes=ocred_bytes,
                validate_page_context=verify_context,
            )
            committed = pdic_file.read_bytes()
            _verify_pdic_serialized_rows(committed, intended, image.width, pages_meta)
            verify_context()
            if pdic_file.read_bytes() != committed or _optional_bytes(ocred_path) != ocred_bytes:
                raise RuntimeError("当前页 OCR 保存后文件已变化，请核对磁盘结果")
            return texts
        finally:
            image.close()

    def done(_completed, _total, stopped, results, error):
        if self.project is not project or self.current_page != page:
            return
        if error is None and not results:
            return
        # Stop can arrive after the one-page worker has published both files.
        # The committed disk PDIC must still replace the old editor state,
        # especially when the batch dispatcher is about to close the window.
        # On failure, a post-write exception can also leave disk newer.
        self._batch_reload_required_page = page
        try:
            reloaded = self.load_page(page_index, skip_current_save=True)
        except Exception:
            reloaded = False
        if reloaded is False or self._batch_reload_required_page is not None:
            self.status_var.set("OCR 结果未确认，当前页需要重新加载后才能保存或退出。")
            return
        if error is not None:
            self.status_var.set("OCR 发生异常，已重新读取磁盘 PDIC；请核对 OCRed 文件。")
            return
        texts = list(results[-1])
        suffix = "（停止前已保存）" if stopped else ""
        self.status_var.set(f"{engine_name} OCR 完成：{len(texts)} 个词条{suffix}")

    self._start_batch_task(
        "当前页 OCR", [page_index], worker, done,
        item_label=lambda _item: page.name,
        allow_page_navigation=False, flush_deferred_save=False,
    )
