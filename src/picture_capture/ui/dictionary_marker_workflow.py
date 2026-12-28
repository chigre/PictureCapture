"""Selected-scope workflow for dictionary-specific auxiliary and SECTION lines."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
from pathlib import Path
from typing import Any

from PIL import Image

from ..crop.auxiliary_lines import (
    AuxiliaryLine,
    publish_auxiliary_edit,
    read_auxiliary_edit_source,
)
from ..detection.dictionary_patterns import match_dictionary_patterns
from ..io.formats import parse_pdic_bytes, pdic_path
from ..persistence.dictionary_patterns import read_patterns
from ..persistence.page_sections import (
    PageSection,
    SectionPublishRetry,
    parse_page_sections_bytes,
    write_page_sections,
)
from ..persistence.project_storage import (
    page_sections_path_for_image,
    page_sections_read_path_for_image,
)
from ..preprocess.analysis_image import normalize_page_rgb
from ..profile.semantics import effective_page_settings, page_template_analysis_image
from ..processing import derive_geometry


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


def _image_revision(page: Path) -> tuple[int, int, int, int, int]:
    stat = page.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _anchor_column(geometry, x, y, *, edge_only=False):
    """Classify a source anchor against the live per-row geometry.

    Prefer the nearest column start when an anchor lies close to its edge.
    For hand-drawn auxiliary lines also permit in-column anchor positions.
    Never assign a gutter/outside anchor to a distant column by default.
    """
    starts = [float(geometry.x_at(i, y)) for i in range(len(geometry.column_starts))]
    widths = list(getattr(geometry, "column_widths", ()))
    if not starts:
        return None
    nearest = min(range(len(starts)), key=lambda i: abs(starts[i]-x))
    width = float(widths[nearest]) if nearest < len(widths) else 0.
    # At least 12 pixels for manually placed points on the edge; scaled
    # tolerance accounts for page size and the existing left-side drift.
    edge_tolerance = max(12., .10*width)
    if abs(starts[nearest]-x) <= edge_tolerance:
        return nearest
    if edge_only:
        return None
    for col,(start,col_width) in enumerate(zip(starts,widths)):
        if start <= x <= start+float(col_width):
            return col
    return None


def _ordinary_line_conflicts(entries, markers, geometry, source_size):
    """Report nearby ordinary PDIC anchors, without mutating any line layer."""
    result = []
    for entry_index, entry in enumerate(entries):
        if not (0 <= entry.x < source_size[0] and 0 <= entry.y < source_size[1]):
            continue
        x, y = geometry.transform.source_to_canonical_point(entry.x, entry.y, source_size)
        column = _anchor_column(geometry, x, y, edge_only=True)
        if column is None:
            continue
        for marker in markers:
            if column != marker["column"]:
                continue
            _, top, _, bottom = marker["glyph_box"]
            tolerance = max(12, round((bottom-top)*.35))
            if min(abs(y-top), abs(y-marker["top_v"])) <= tolerance:
                result.append({"entry_index":entry_index, "source_x":entry.x,
                               "source_y":entry.y, "canonical_x":x,"canonical_y":y,
                               "column":column, "role":marker["role"],
                               "proposed_top_v":marker["top_v"], "word":str(entry.word or ""),
                               "glyph_box":list(marker["glyph_box"]),
                               "score":marker.get("score"),
                               "line_delta_v":float(y-marker["top_v"]),
                               "glyph_delta_v":float(y-top),
                               "tolerance_px":tolerance})
    # Preserve all links: a nearby line is not permission to delete.
    entry_counts = {}
    marker_counts = {}
    for item in result:
        key = (item["role"],item["column"],item["proposed_top_v"])
        marker_counts[key] = marker_counts.get(key,0)+1
        index = item["entry_index"]
        entry_counts[index] = entry_counts.get(index,0)+1
    for item in result:
        key = (item["role"],item["column"],item["proposed_top_v"])
        item["ambiguous"] = entry_counts[item["entry_index"]]>1 or marker_counts[key]>1
        item["review_class"] = ("ambiguous" if item["ambiguous"] else
                                "named_entry" if item["word"].strip() else "unnamed_overlap")
    return result


def _left_ink_evidence(canonical, x, y, character_height):
    """Measure a small canonical headword patch, never classify/delete from it."""
    height = max(1, round(float(character_height)))
    left = round(x)+max(1,round(height/7))
    top = round(y)
    right = left+2*height
    bottom = top+height
    box = (max(0,left),max(0,top),min(canonical.width,right),min(canonical.height,bottom))
    if box[2]<=box[0] or box[3]<=box[1]:
        return None
    with canonical.crop(box) as patch, patch.convert("L") as gray:
        histogram=gray.histogram()
    return {"box":list(box),"dark_fraction":sum(histogram[:128])/((box[2]-box[0])*(box[3]-box[1])),
            "gray_cutoff":128,"character_height_px":height}


def _analyse_dictionary_page(
    page: Path,
    settings,
    index: int,
    mode: str,
    samples,
    threshold: float,
) -> dict[str, Any]:
    """Match local visual templates and return a non-published proposal."""
    source = canonical = None
    try:
        revision = _image_revision(page)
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
        headings, section_heading, pattern_warnings = match_dictionary_patterns(
            canonical, geometry, samples, mode=mode, threshold=threshold,
        )

        def raw_marker(hit, role):
            gap = max(2, round(hit.height * (0.12 if role == "auxiliary" else 0.15)))
            return {"role": role, "column": hit.column_index,
                    "top_v": max(1, min(canonical_height-1, hit.top_v-gap)),
                    "glyph_box": [hit.x,hit.top_v,hit.x+hit.width,hit.top_v+hit.height],
                    "score": hit.score}

        raw_matches = [raw_marker(hit, "auxiliary") for hit in headings]
        if section_heading is not None:
            raw_matches.append(raw_marker(section_heading, "section"))
        result: dict[str, Any] = {
            "status": "ok",
            "page": page,
            "index": index,
            "image_revision": revision,
            "auxiliary_count": 0,
            "section_candidate": None,
            "pattern_warnings": tuple(pattern_warnings),
            "layout_transform": geometry.transform.kind,
            "review_auxiliary": [],
            "raw_matches": raw_matches,
            "canonical_size": [canonical_width, canonical_height],
            "ordinary_conflicts": [],
            "existing_auxiliary_preview": [],
            "existing_section_preview": [],
        }
        # Diagnostic only: do not infer a deletion from visual similarity.
        if raw_matches:
            try:
                pdic = pdic_path(page)
                if pdic.exists():
                    pdic_bytes = pdic.read_bytes()
                    entries = parse_pdic_bytes(pdic, pdic_bytes)
                    result["ordinary_pdic_sha256"] = hashlib.sha256(pdic_bytes).hexdigest()
                    result["ordinary_conflicts"] = _ordinary_line_conflicts(entries, raw_matches, geometry, source.size)
                    for conflict in result["ordinary_conflicts"]:
                        conflict["left_ink"] = _left_ink_evidence(
                            canonical, conflict["canonical_x"], conflict["canonical_y"],
                            getattr(effective,"character_height",84) or 84,
                        )
            except (OSError, ValueError, TypeError, OverflowError) as exc:
                result["pattern_warnings"] += (f"普通PDIC冲突检查失败：{exc}",)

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
                result["existing_auxiliary_preview"].append([point[0],point[1]])
            additions = []
            new_canonical: list[tuple[int, float]] = []
            for heading in headings:
                gap = max(2, round(heading.height * 0.12))
                line_v = int(round(heading.top_v - gap))
                line_v = max(1, min(int(canonical_height) - 1, line_v))
                if not (0 < line_v < min(int(canonical_height), int(round(geometry.bottom)))):
                    continue
                start_x = max(0.0, min(float(canonical_width-1), float(geometry.x_at(heading.column_index, line_v))))
                duplicate = False
                for old_x, old_v in existing_canonical:
                    old_column = _anchor_column(geometry, old_x, old_v)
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
                result["review_auxiliary"].append({
                    "column": heading.column_index, "top_v": line_v,
                    "x0": start_x, "x1": min(canonical_width, start_x+float(geometry.column_widths[heading.column_index])),
                    "glyph_box": [heading.x, heading.top_v, heading.x+heading.width, heading.top_v+heading.height],
                    "score": heading.score,
                })
            result["auxiliary_expected"] = expected
            result["auxiliary_lines"] = list(existing) + additions
            result["auxiliary_count"] = len(additions)
            result["auxiliary_total"] = len(existing) + len(additions)

        if mode in {"section", "both"}:
            canonical_path, expected, fallback, source_bytes = _page_section_retry_state(page)
            existing_sections = parse_page_sections_bytes(page, source_bytes, source_size=source.size)
            if existing_sections:
                result["section_skip"] = "existing"
                result["existing_section_preview"] = [
                    [section.top_v, section.bottom_v] for section in existing_sections
                ]
            elif source_bytes is not None:
                # A present but empty/unreadable sidecar is not silently replaced.
                result["section_skip"] = "existing_empty_or_invalid"
            elif section_heading is None:
                result["section_skip"] = "not_found"
            else:
                gap = max(2, round(section_heading.height * 0.15))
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
                        "score": section_heading.score,
                        "glyph_box": [section_heading.x, section_heading.top_v,
                                      section_heading.x+section_heading.width, section_heading.top_v+section_heading.height],
                    }
        # Auxiliary and SECTION are independent persisted layers. In both
        # mode, a coincident SECTION must not erase a valid X画 auxiliary
        # proposal; it might fail publication, or be removed later.
        if _image_revision(page) != revision:
            raise RuntimeError("原图在分析期间发生变化，请重新识别")
        return result
    except Exception as exc:
        return {
            "status": "error",
            "page": page,
            "index": index,
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        if canonical is not None and canonical is not source:
            canonical.close()
        if source is not None:
            source.close()


@dataclass
class MarkerPublication:
    auxiliary_pages: int = 0
    auxiliary_lines: int = 0
    section_pages: int = 0
    changed_indices: set[int] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)


def _write_dictionary_marker_proposals(app, mode: str, results: list[dict[str, Any]]) -> MarkerPublication:
    from .line_edit_lock import block_line_edit_if_locked
    outcome = MarkerPublication()
    errors = outcome.errors
    if block_line_edit_if_locked(app, "写入自动辅助线或Section线"):
        errors.append("画线已锁定，未写入任何候选")
        return outcome
    for result in results:
        if result.get("status") != "ok":
            errors.append(f"{Path(result.get('page', '?')).name}: {result.get('error', 'pattern matching failed')}")
            continue
        page = Path(result["page"])
        try:
            if _image_revision(page) != result.get("image_revision"):
                raise RuntimeError("原图在确认前发生变化，请重新识别")
        except (OSError, RuntimeError) as exc:
            errors.append(f"{page.name}: {exc}")
            continue
        if mode in {"auxiliary", "both"} and result.get("auxiliary_count", 0):
            try:
                publish_auxiliary_edit(
                    page,
                    result["auxiliary_lines"],
                    expected=result["auxiliary_expected"],
                )
                outcome.auxiliary_pages += 1
                outcome.auxiliary_lines += int(result["auxiliary_count"])
                outcome.changed_indices.add(int(result["index"]))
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
                outcome.section_pages += 1
                outcome.changed_indices.add(int(result["index"]))
            except Exception as exc:
                errors.append(f"{page.name} Section: {type(exc).__name__}: {exc}")
    return outcome


def _validate_marker_batch_snapshot(app, project, pages, settings, samples, threshold):
    """Fail closed when a pending proposal no longer represents the active project."""
    if app.project is not project or tuple(project.images) != pages:
        return "项目或页序已改变"
    if app.settings != settings:
        return "项目参数已改变"
    try:
        current = read_patterns(Path(project.root))
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        return f"图案配置无法重新核对：{exc}"
    if current != (samples, threshold):
        return "图案样本或相似度已改变"
    if getattr(app, "_ui_close_requested", False) or getattr(app, "_batch_close_after_stop", False):
        return "程序正在关闭"
    return None


def auto_draw_dictionary_markers_selected_scope(app, *, mode: str, audit_only: bool = False) -> None:
    """Match selected pages visually, or inspect them without any publication."""
    if mode not in {"auxiliary", "section", "both"}:
        raise ValueError(f"Unsupported dictionary marker mode: {mode}")
    from .line_edit_lock import block_line_edit_if_locked
    if not audit_only and block_line_edit_if_locked(app, "自动生成辅助线或Section线"):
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
    indices = list(dict.fromkeys(int(i) for i in app.selected_page_indices()))
    if not indices:
        app.status_var.set("当前没有选中的页面范围")
        return
    project = app.project
    pages = tuple(project.images)
    settings_snapshot = replace(app.settings)
    from tkinter import messagebox
    try:
        samples, threshold = read_patterns(Path(project.root))
        required = {"auxiliary", "section"} if mode == "both" else {mode}
        if not required.issubset({s["role"] for s in samples}):
            app.status_var.set("请先在【画线】菜单的【图案样本】中框选画/部字形；不会回退到OCR")
            messagebox.showinfo("自动画线", "请先设置所需的图案样本（画/畫、部）。", parent=app)
            return
    except (OSError, ValueError, TypeError, KeyError) as exc:
        messagebox.showerror("图案设置", str(exc), parent=app)
        return
    title = {
        "auxiliary": "自动辅助线",
        "section": "自动Section线",
        "both": "自动辅助线 + Section线",
    }[mode]
    if audit_only:
        title = "只读检查：" + title

    def worker(index: int, position: int, total: int):
        return _analyse_dictionary_page(
            Path(pages[int(index)]), settings_snapshot, int(index), mode, samples, threshold,
        )

    def done(completed, total, stopped, results, error):
        invalid = _validate_marker_batch_snapshot(app, project, pages, settings_snapshot, samples, threshold)
        if invalid:
            app.status_var.set(f"{title}：{invalid}，已取消写入")
            return
        proposals = [row for row in results if row and row.get("status") == "ok"]
        failures = [row for row in results if row and row.get("status") != "ok"]
        auxiliary_count = sum(int(row.get("auxiliary_count", 0)) for row in proposals)
        section_count = sum(bool(row.get("section_candidate")) for row in proposals)
        existing_sections = sum(row.get("section_skip") == "existing" for row in proposals)
        skipped_sections = sum(
            row.get("section_skip") in {"not_found", "existing_empty_or_invalid", "invalid_geometry"}
            for row in proposals
        )
        pattern_warnings = sum(bool(row.get("pattern_warnings")) for row in proposals)
        preview = (
            f"已检查 {completed}/{total} 页。\n"
            f"辅助线候选：{auxiliary_count} 条（合并现有辅助线，不重复添加）\n"
            f"Section候选：{section_count} 页（仅取中间栏第一处部图案；已有Section不会覆盖）\n"
            f"已有Section跳过：{existing_sections} 页；未识别/无效跳过：{skipped_sections} 页\n"
            f"图案匹配有警告：{pattern_warnings} 页；失败：{len(failures)} 页。\n\n"
            "自动线会写入独立辅助线/Section数据，不修改PDIC词条和文字。\n"
            "建议写入后抽查页面，确认线位于目标文字上方。\n\n"
            "是否写入以上图案匹配结果？"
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
        conflict_count = sum(len(row.get("ordinary_conflicts", [])) for row in proposals)
        if audit_only:
            if app.winfo_exists():
                from .dictionary_pattern_review import review_dictionary_proposals
                review_dictionary_proposals(app, results, title=title, read_only=True)
            app.status_var.set(f"{title}：检查 {completed}/{total} 页，普通线冲突 {conflict_count} 处，失败 {len(failures)} 页；未写入任何画线")
            return
        if not auxiliary_count and not section_count and not conflict_count and not pattern_warnings and not failures:
            app.status_var.set(f"{title}完成：没有可写入的候选；图案匹配有警告 {pattern_warnings} 页，失败 {len(failures)} 页")
            return
        if not app.winfo_exists():
            return
        from tkinter import messagebox
        from .dictionary_pattern_review import filter_reviewed_proposals, review_dictionary_proposals
        selected = review_dictionary_proposals(app, results, title=title)
        if selected is None:
            app.status_var.set(f"{title}：已取消写入")
            return
        proposals = filter_reviewed_proposals(proposals, selected)
        approved_aux = sum(int(row.get("auxiliary_count", 0)) for row in proposals)
        approved_section = sum(bool(row.get("section_candidate")) for row in proposals)
        if not approved_aux and not approved_section:
            app.status_var.set(f"{title}：没有选中可写入的候选；发现普通线冲突 {conflict_count} 处（未修改PDIC）")
            return
        preview += (f"\n\n本次实际勾选 {len(proposals)} 页：辅助线 {approved_aux} 条，"
                    f"Section {approved_section} 页。仅写入勾选页面。")
        if not messagebox.askyesno(title, preview, parent=app):
            app.status_var.set(f"{title}：已取消写入")
            return
        invalid = _validate_marker_batch_snapshot(app, project, pages, settings_snapshot, samples, threshold)
        if invalid:
            app.status_var.set(f"{title}：{invalid}，已取消写入，请重新匹配")
            return
        if block_line_edit_if_locked(app, "写入自动辅助线或Section线"):
            return
        outcome = _write_dictionary_marker_proposals(app, mode, proposals)
        publish_errors = outcome.errors
        changed_indices = outcome.changed_indices
        for index in changed_indices:
            try:
                app._update_page_row(index)
            except (AttributeError, OSError, ValueError):
                pass
        if app.current_index in changed_indices and app.current_index >= 0:
            app.load_page(app.current_index, skip_current_save=True)
        status = (
            f"{title}写入完成：辅助线 {outcome.auxiliary_lines} 条，"
            f"覆盖 {outcome.auxiliary_pages} 页；Section {outcome.section_pages} 页。"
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

    if audit_only:
        app._start_batch_task(
            title, indices, worker, done,
            item_label=lambda index: Path(pages[int(index)]).name,
            foreground_page_edit=False, allow_page_navigation=False,
            allow_pdic_edits=False, refresh_page_quality=False, flush_deferred_save=False,
        )
        return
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
