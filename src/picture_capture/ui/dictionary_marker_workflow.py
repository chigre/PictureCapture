"""Selected-scope workflow for dictionary-specific auxiliary and SECTION lines."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from PIL import Image

from ..crop.auxiliary_lines import (
    AuxiliaryLine,
    publish_auxiliary_edit,
    read_auxiliary_edit_source,
)
from ..detection.dictionary_markers import (
    detect_dictionary_section_heading,
    detect_dictionary_stroke_headings,
)
from ..persistence.page_sections import (
    PageSection,
    SectionPublishRetry,
    read_page_sections,
    write_page_sections,
)
from ..persistence.project_storage import (
    page_sections_path_for_image,
    page_sections_read_path_for_image,
)
from ..preprocess.analysis_image import normalize_page_rgb
from ..profile.semantics import effective_page_settings, page_template_analysis_image
from ..processing import derive_geometry
from ..ocr_channel import OcrChannelSession


def _records_with_offset(records, x_offset: int, y_offset: int):
    from types import SimpleNamespace

    result = []
    for record in records:
        x0, y0, x1, y1 = record.box
        result.append(SimpleNamespace(
            text=record.text,
            confidence=record.confidence,
            box=(
                int(x0) + x_offset, int(y0) + y_offset,
                int(x1) + x_offset, int(y1) + y_offset,
            ),
        ))
    return result


def _run_dictionary_ocr(image, settings, geometry):
    session = OcrChannelSession(settings)
    records = []
    errors = []
    primary = session.run_tesseract_records(image, psm=6)
    if primary.error:
        errors.append(str(primary.error))
    else:
        records.extend(primary.records)

    headings = detect_dictionary_stroke_headings(
        records, geometry,
        character_height=float(getattr(settings, "character_height", 84) or 84),
    )
    section = detect_dictionary_section_heading(records, geometry)
    # Always combine sparse-text segmentation with block-text segmentation:
    # individual X画 labels can be missed even when another label was found.
    fallback = session.run_tesseract_records(image, psm=11)
    if fallback.error:
        errors.append(str(fallback.error))
    else:
        records.extend(fallback.records)
    headings = detect_dictionary_stroke_headings(
        records, geometry,
        character_height=float(getattr(settings, "character_height", 84) or 84),
    )
    section = detect_dictionary_section_heading(records, geometry)

    # Run sparse-text OCR on each physical column as well. A full-page pass
    # may find one X画 label and still miss later labels in that same column.
    canonical = image
    starts = list(getattr(geometry, "column_starts", ()) or ())
    widths = list(getattr(geometry, "column_widths", ()) or ())
    for column in range(min(len(starts), len(widths))):
        left = max(0, int(round(float(starts[column]) - 12)))
        right = min(canonical.width, int(round(float(starts[column]) + float(widths[column]) + 12)))
        if right <= left:
            continue
        crop = canonical.crop((left, 0, right, canonical.height))
        try:
            retry = session.run_tesseract_records(crop, psm=11)
        finally:
            crop.close()
        if retry.error:
            errors.append(str(retry.error))
            continue
        records.extend(_records_with_offset(retry.records, left, 0))
    headings = detect_dictionary_stroke_headings(
        records, geometry,
        character_height=float(getattr(settings, "character_height", 84) or 84),
    )
    section = detect_dictionary_section_heading(records, geometry)

    # PSM 6 on a three-column page can miss a sparse heading in one column.
    # Retry only those columns with no candidate, using their canonical crop.
    missing_columns = [
        column for column in range(min(len(starts), len(widths)))
        if not any(item.column_index == column for item in headings)
    ]
    for column in missing_columns:
        left = max(0, int(round(float(starts[column]) - 12)))
        right = min(canonical.width, int(round(float(starts[column]) + float(widths[column]) + 12)))
        if right <= left:
            continue
        crop = canonical.crop((left, 0, right, canonical.height))
        try:
            retry = session.run_tesseract_records(crop, psm=6)
        finally:
            crop.close()
        if retry.error:
            errors.append(str(retry.error))
            continue
        records.extend(_records_with_offset(retry.records, left, 0))
        headings = detect_dictionary_stroke_headings(
            records, geometry,
            character_height=float(getattr(settings, "character_height", 84) or 84),
        )

    if section is None and len(starts) > 1:
        middle = min(len(starts), len(widths)) // 2
        left = max(0, int(round(float(starts[middle]) - 12)))
        right = min(canonical.width, int(round(float(starts[middle]) + float(widths[middle]) + 12)))
        crop = canonical.crop((left, 0, right, canonical.height))
        try:
            retry = session.run_tesseract_records(crop, psm=6)
        finally:
            crop.close()
        if retry.error:
            errors.append(str(retry.error))
        else:
            records.extend(_records_with_offset(retry.records, left, 0))
            section = detect_dictionary_section_heading(records, geometry)

    # OCR fallbacks use the same canonical image and page geometry.
    return headings, section, errors


def _page_section_retry_state(page: Path):
    canonical_path = page_sections_path_for_image(page)
    read_path = page_sections_read_path_for_image(page)
    source = read_path.read_bytes() if read_path.exists() else None
    fallback = None
    if source is not None and read_path != canonical_path:
        fallback = (read_path, source)
        expected = None
    elif read_path == canonical_path:
        expected = source
    else:
        expected = None
    return canonical_path, expected, fallback, source


def _analyse_dictionary_page(
    page: Path,
    settings,
    index: int,
    mode: str,
) -> dict[str, Any]:
    """Read/OCR one page and return a non-published proposal."""
    try:
        with Image.open(page) as opened:
            source = normalize_page_rgb(opened)
        effective = effective_page_settings(settings, source.size, index)
        analysis = page_template_analysis_image(source, effective, index)
        try:
            geometry = derive_geometry(analysis, effective)
        finally:
            if analysis is not source:
                try:
                    analysis.close()
                except (AttributeError, OSError):
                    pass
        canonical_width, canonical_height = geometry.transform.canonical_size(source.size)
        canonical = geometry.transform.canonical_image_for_analysis(source)
        try:
            headings, section_heading, ocr_errors = _run_dictionary_ocr(
                canonical, effective, geometry,
            )
        finally:
            canonical.close()

        result: dict[str, Any] = {
            "status": "ok",
            "page": page,
            "index": index,
            "auxiliary_count": 0,
            "section_candidate": None,
            "ocr_errors": tuple(ocr_errors),
        }
        if mode in {"auxiliary", "both"}:
            expected, existing = read_auxiliary_edit_source(page, strict=True)
            existing_canonical = []
            for line in existing:
                try:
                    point = geometry.transform.source_to_canonical_point(
                        line.x, line.y, source.size,
                    )
                except (TypeError, ValueError, AttributeError):
                    continue
                existing_canonical.append((point[0], point[1]))
            additions = []
            new_canonical: list[tuple[int, float]] = []
            for heading in headings:
                gap = max(6, round(float(getattr(effective, "character_height", 84) or 84) * 0.12))
                line_v = int(round(heading.top_v - gap))
                line_v = max(1, min(int(canonical_height) - 1, line_v))
                if not (0 < line_v < min(int(canonical_height), int(round(geometry.bottom)))):
                    continue
                start_x = float(geometry.x_at(heading.column_index, line_v))
                duplicate = False
                for old_x, old_v in existing_canonical:
                    old_column = None
                    for col, (col_start, col_width) in enumerate(zip(geometry.column_starts, geometry.column_widths)):
                        if float(col_start) - 2 <= old_x <= float(col_start) + float(col_width) + 2:
                            old_column = col
                            break
                    if old_column == heading.column_index and abs(old_v - line_v) <= max(
                        14, round(float(getattr(effective, "character_height", 84) or 84) * 0.35),
                    ):
                        duplicate = True
                        break
                if duplicate:
                    continue
                tolerance = max(
                    14, round(float(getattr(effective, "character_height", 84) or 84) * 0.35),
                )
                if any(
                    old_column == heading.column_index and abs(old_v - line_v) <= tolerance
                    for old_column, old_v in new_canonical
                ):
                    continue
                source_point = geometry.transform.canonical_to_source_point(
                    start_x, line_v, source.size,
                )
                additions.append(AuxiliaryLine(
                    int(round(source_point[0])), int(round(source_point[1])),
                ))
                new_canonical.append((heading.column_index, line_v))
            result["auxiliary_expected"] = expected
            result["auxiliary_lines"] = list(existing) + additions
            result["auxiliary_count"] = len(additions)
            result["auxiliary_total"] = len(existing) + len(additions)

        if mode in {"section", "both"}:
            existing_sections = read_page_sections(page)
            canonical_path, expected, fallback, source_bytes = _page_section_retry_state(page)
            if existing_sections:
                result["section_skip"] = "existing"
            elif source_bytes is not None:
                # A present but empty/unreadable sidecar is not silently replaced.
                result["section_skip"] = "existing_empty_or_invalid"
            elif section_heading is None:
                result["section_skip"] = "not_found"
            else:
                gap = max(8, round(float(getattr(effective, "character_height", 84) or 84) * 0.15))
                top_v = max(1, int(round(section_heading.top_v - gap)))
                bottom_v = min(int(canonical_height), int(round(geometry.bottom)))
                if bottom_v - top_v <= 1:
                    result["section_skip"] = "invalid_geometry"
                else:
                    result["section_candidate"] = {
                        "top_v": top_v,
                        "bottom_v": bottom_v,
                        "canonical_width": int(canonical_width),
                        "canonical_height": int(canonical_height),
                        "layout_transform": geometry.transform.kind,
                        "path": canonical_path,
                        "expected": expected,
                        "expected_fallback": fallback,
                        "label": section_heading.text,
                    }
        # A full-width SECTION boundary already covers the middle-column X画
        # guide when both headings share the same header row. Avoid drawing
        # two nearly coincident lines over one another.
        section_candidate = result.get("section_candidate")
        if mode in {"auxiliary", "both"} and section_candidate and additions:
            middle_column = max(0, len(geometry.column_starts) // 2)
            section_top = int(section_candidate["top_v"])
            tolerance = max(4, round(float(getattr(effective, "character_height", 84) or 84) * 0.08))
            kept = [
                (line, meta) for line, meta in zip(additions, new_canonical)
                if not (meta[0] == middle_column and abs(int(meta[1]) - section_top) <= tolerance)
            ]
            additions = [line for line, _meta in kept]
            new_canonical = [meta for _line, meta in kept]
            result["auxiliary_lines"] = list(existing) + additions
            result["auxiliary_count"] = len(additions)
            result["auxiliary_total"] = len(existing) + len(additions)
        try:
            source.close()
        except (AttributeError, OSError):
            pass
        return result
    except Exception as exc:
        return {
            "status": "error",
            "page": page,
            "index": index,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _write_dictionary_marker_proposals(app, mode: str, results: list[dict[str, Any]]) -> tuple[int, int, list[str]]:
    auxiliary_pages = 0
    section_pages = 0
    errors: list[str] = []
    for result in results:
        if result.get("status") != "ok":
            errors.append(f"{Path(result.get('page', '?')).name}: {result.get('error', 'OCR failed')}")
            continue
        page = Path(result["page"])
        if mode in {"auxiliary", "both"} and result.get("auxiliary_count", 0):
            try:
                publish_auxiliary_edit(
                    page,
                    result["auxiliary_lines"],
                    expected=result["auxiliary_expected"],
                )
                auxiliary_pages += 1
            except Exception as exc:
                errors.append(f"{page.name} 辅助线: {type(exc).__name__}: {exc}")
        proposal = result.get("section_candidate")
        if mode in {"section", "both"} and proposal:
            try:
                retry = SectionPublishRetry(
                    path=proposal["path"],
                    expected=proposal["expected"],
                    expected_fallback=proposal["expected_fallback"],
                )
                write_page_sections(
                    page,
                    [PageSection(proposal["top_v"], proposal["bottom_v"])],
                    canonical_width=proposal["canonical_width"],
                    canonical_height=proposal["canonical_height"],
                    layout_transform=proposal["layout_transform"],
                    retry=retry,
                )
                section_pages += 1
            except Exception as exc:
                errors.append(f"{page.name} Section: {type(exc).__name__}: {exc}")
    return auxiliary_pages, section_pages, errors


def auto_draw_dictionary_markers_selected_scope(app, *, mode: str) -> None:
    """OCR the selected page scope, preview the proposal count, then publish."""
    if mode not in {"auxiliary", "section", "both"}:
        raise ValueError(f"Unsupported dictionary marker mode: {mode}")
    from .line_edit_lock import block_line_edit_if_locked
    if block_line_edit_if_locked(app, "自动生成辅助线或Section线"):
        return
    if not app.project or not app.project.images:
        app.status_var.set("请先打开词典项目")
        return
    if bool(getattr(app, "_section_editing", False)):
        app.status_var.set("请先退出当前 Section 编辑模式，再自动生成 Section 线")
        return
    auxiliary_mode = getattr(app, "auxiliary_mode_var", None)
    if auxiliary_mode is not None and bool(auxiliary_mode.get()):
        app.status_var.set("请先退出手动辅助线模式，再执行自动生成")
        return
    indices = list(app.selected_page_indices())
    if not indices:
        app.status_var.set("当前没有选中的页面范围")
        return
    project = app.project
    pages = tuple(project.images)
    settings_snapshot = replace(app.settings)
    title = {
        "auxiliary": "自动辅助线",
        "section": "自动Section线",
        "both": "自动辅助线 + Section线",
    }[mode]

    def worker(index: int, position: int, total: int):
        return _analyse_dictionary_page(
            Path(pages[int(index)]), settings_snapshot, int(index), mode,
        )

    def done(completed, total, stopped, results, error):
        proposals = [row for row in results if row and row.get("status") == "ok"]
        failures = [row for row in results if row and row.get("status") != "ok"]
        auxiliary_count = sum(int(row.get("auxiliary_count", 0)) for row in proposals)
        section_count = sum(bool(row.get("section_candidate")) for row in proposals)
        existing_sections = sum(row.get("section_skip") == "existing" for row in proposals)
        skipped_sections = sum(
            row.get("section_skip") in {"not_found", "existing_empty_or_invalid", "invalid_geometry"}
            for row in proposals
        )
        ocr_warnings = sum(bool(row.get("ocr_errors")) for row in proposals)
        preview = (
            f"已检查 {completed}/{total} 页。\n"
            f"辅助线候选：{auxiliary_count} 条（合并现有辅助线，不重复添加）\n"
            f"Section候选：{section_count} 页（仅取中间栏第一处 X部；已有Section不会覆盖）\n"
            f"已有Section跳过：{existing_sections} 页；未识别/无效跳过：{skipped_sections} 页\n"
            f"OCR有警告：{ocr_warnings} 页；失败：{len(failures)} 页。\n\n"
            "自动线会写入独立辅助线/Section数据，不修改PDIC词条和文字。\n"
            "建议写入后抽查页面，确认线位于目标文字上方。\n\n"
            "是否写入以上识别结果？"
        )
        detail_lines = []
        for row in proposals:
            count = int(row.get("auxiliary_count", 0))
            has_section = bool(row.get("section_candidate"))
            if count or has_section:
                page_label = Path(row.get("page") or "").name
                detail = f"{page_label}：辅助线 {count} 条"
                if has_section:
                    detail += "；有 Section 候选"
                detail_lines.append(detail)
        if detail_lines:
            preview += "\n\n逐页候选（最多20页）：\n" + "\n".join(detail_lines[:20])
            if len(detail_lines) > 20:
                preview += f"\n……另有 {len(detail_lines) - 20} 页候选"
        if not proposals:
            app.status_var.set(f"{title}完成：没有可写入的候选")
            return
        if not app.winfo_exists():
            return
        from tkinter import messagebox
        if not messagebox.askyesno(title, preview, parent=app):
            app.status_var.set(f"{title}：已取消写入")
            return
        aux_pages, section_pages, publish_errors = _write_dictionary_marker_proposals(
            app, mode, proposals,
        )
        changed_indices = {
            int(row["index"]) for row in proposals
            if (mode in {"auxiliary", "both"} and row.get("auxiliary_count", 0))
            or (mode in {"section", "both"} and row.get("section_candidate"))
        }
        for index in changed_indices:
            try:
                app._update_page_row(index)
            except (AttributeError, OSError, ValueError):
                pass
        if app.current_index in changed_indices and app.current_index >= 0:
            app.load_page(app.current_index, skip_current_save=True)
        status = (
            f"{title}写入完成：辅助线 {sum(int(row.get('auxiliary_count', 0)) for row in proposals)} 条，"
            f"覆盖 {aux_pages} 页；Section {section_pages} 页。"
        )
        if stopped:
            status += "（任务已停止，以上仅包含已完成页面）"
        if error is not None:
            status += f"；批处理错误：{error}"
        if publish_errors:
            status += f"；写入失败 {len(publish_errors)} 项"
        app.status_var.set(status)
        if publish_errors:
            messagebox.showwarning(title, "\n".join(publish_errors[:12]), parent=app)

    app._start_batch_task(
        title,
        indices,
        worker,
        done,
        item_label=lambda index: Path(pages[int(index)]).name,
        foreground_page_edit=True,
        allow_page_navigation=True,
        allow_pdic_edits=False,
        refresh_page_quality=False,
    )
