"""Canvas interactions for independent, undoable auxiliary crop lines."""
from __future__ import annotations

import tkinter as tk

from .line_edit_lock import block_line_edit_if_locked

from ..crop.auxiliary_lines import (
    AuxiliaryLine, AuxiliaryLineConflict, AuxiliaryLineEdits, AuxiliaryPublicationUnconfirmed,
    publish_auxiliary_edit, read_auxiliary_edit_source,
)
from ..processing import column_index_for_click
from ..persistence.page_sections import v_is_inside_sections
from ..proofreading.main_editor_sync import stage_main_only_editor_draft_for_view
from .overlay_layout_helpers import (
    canonical_headword_marker_span, effective_overlay_column_width,
)
from .overlay_delete_button import create_overlay_delete_button


class AuxiliaryLineController:
    def __init__(self, app):
        self.app = app
        self._read_failed = False
        self._saved_bytes = None
        self._drag_owner = None
        self._preview_layer = None

    def _clear_drag(self):
        self.app._auxiliary_drag = None
        self._drag_owner = None

    def _same_drag_page(self):
        app = self.app
        owner = self._drag_owner
        return (owner is not None and vars(app).get("project") is owner[0]
                and vars(app).get("current_page") == owner[1]
                and vars(app).get("image") is owner[2])

    def _owns_drag(self, active):
        if not self._same_drag_page():
            return False
        app = self.app
        _, _, _, edits, rows, index, marker = self._drag_owner
        return (app._auxiliary_edits is edits and edits.lines is rows
                and active[0] == index and 0 <= index < len(rows)
                and rows[index] is marker)

    def _reject_stale_drag(self):
        same_page = self._same_drag_page()
        self._clear_drag()
        # Never redraw a different page on behalf of an old gesture, and
        # keep the existing text-draft guard for any same-page repaint.
        if same_page and stage_main_only_editor_draft_for_view(self.app):
            self.app.redraw()
        self.app.status_var.set("辅助线拖动来源已改变；未保存，请重新选择辅助线。")

    def toggle_mode(self):
        app = self.app
        if block_line_edit_if_locked(app, "进入或退出辅助线编辑模式"):
            return
        if app.auxiliary_mode_var.get() and (app.polygon_draw_var.get() or app._section_editing):
            app.auxiliary_mode_var.set(False)
            app.status_var.set("请先结束 PPP/SECTION 编辑，再启用辅助线模式")
            return
        if not stage_main_only_editor_draft_for_view(app):
            app.auxiliary_mode_var.set(not app.auxiliary_mode_var.get())
            return
        if app.auxiliary_mode_var.get() and not self._editable():
            app.auxiliary_mode_var.set(False)
        if not app.auxiliary_mode_var.get():
            self._clear_drag()
        app.redraw()

    def load_page(self, page):
        self._preview_layer = None
        self._read_failed = False
        self._saved_bytes = None
        try:
            self._saved_bytes, lines = read_auxiliary_edit_source(page)
        except (OSError, ValueError, RecursionError):
            lines = []
            self._read_failed = True
        self.app._auxiliary_edits = AuxiliaryLineEdits(lines)
        self._clear_drag()

    def _editable(self):
        if self._read_failed:
            self.app.status_var.set("辅助线文件未能安全读取，已保留原文件；请检查文件后重新加载本页。")
            return False
        return True

    def _source_line(self, x, y):
        app = self.app
        geometry = app._get_cached_display_geometry()
        _, v = geometry.source_to_canonical(x, y)
        if app.page_sections and not v_is_inside_sections(
            v, app.page_sections, geometry.top, geometry.bottom,
        ):
            return None
        col = column_index_for_click(x, geometry, y)
        sx, sy = geometry.canonical_to_source(geometry.column_starts[col], v)
        return AuxiliaryLine(int(sx), int(sy))

    def _nearest(self, x, y):
        app = self.app
        geometry = app._get_cached_display_geometry()
        u, v = geometry.source_to_canonical(x, y)
        scale = max(float(app.view_scale), 1e-6)
        tolerance = 11.0 / scale
        found = None
        distance = tolerance
        for i, line in enumerate(app._auxiliary_edits.lines):
            au, av = geometry.source_to_canonical(line.x, line.y)
            column = column_index_for_click(line.x, geometry, line.y)
            left = geometry.column_starts[column]
            _, right = canonical_headword_marker_span(
                left,
                effective_overlay_column_width(
                    geometry, column, app.settings.column_width,
                ),
                app.settings.right_ratio,
            )
            if not left <= u <= right:
                continue
            if abs(v - av) < distance:
                found = i
                distance = abs(v - av)
        return found

    def _apply_edit(self, operation, verb):
        app = self.app
        if block_line_edit_if_locked(app, "修改辅助线"):
            return
        project = vars(app).get("project")
        page = app.current_page
        image = vars(app).get("image")
        edits = app._auxiliary_edits
        rows = edits.lines
        original_rows = tuple(rows)
        expected = self._saved_bytes

        def same_page():
            return (vars(app).get("project") is project and app.current_page == page
                    and vars(app).get("image") is image)

        def same_owner():
            return (same_page() and app._auxiliary_edits is edits
                    and edits.lines is rows and len(rows) == len(original_rows)
                    and all(a is b for a, b in zip(rows, original_rows))
                    and self._saved_bytes == expected and not self._read_failed)

        staged = edits.staged()
        if operation(staged) is False:
            return
        # Preserve independent text input before publication and revalidate
        # the exact staged owner after that potentially reentrant boundary.
        if not stage_main_only_editor_draft_for_view(app):
            return
        if not same_owner():
            app.status_var.set("辅助线编辑来源已改变；本次未保存，请重新选择。")
            return
        try:
            published = publish_auxiliary_edit(page, staged.lines, expected)
        except AuxiliaryLineConflict:
            if same_owner():
                app.redraw()
            app.status_var.set("辅助线文件已被更新，本次编辑未保存；请重新加载本页后再编辑。")
            return
        except AuxiliaryPublicationUnconfirmed:
            if same_page():
                self._read_failed = True
                self._clear_drag()
            app.status_var.set("辅助线保存结果未确认；保留当前状态，请检查文件并重新加载本页。")
            return
        except OSError:
            if same_owner():
                app.redraw()
            app.status_var.set("辅助线未保存，已保留上次保存的状态；请检查磁盘后重试。")
            return
        if not same_owner():
            # The original page's write was verified, but no longer owns the
            # displayed editor. Do not adopt its bytes into a newer page.
            if same_page():
                self._read_failed = True
                self._clear_drag()
            app.status_var.set("辅助线原页已写入；当前编辑来源已改变，请核对并重新加载。")
            return
        self._saved_bytes = published
        edits.accept(staged)
        self._clear_drag()
        app.redraw()
        app.status_var.set(f"辅助线{verb}；独立存储，不计入 PDIC 词条")

    def add(self, x, y):
        """Shift-click always inserts, even if a nearby line could be dragged."""
        if not self._editable():
            return
        marker = self._source_line(x, y)
        if marker is None:
            self.app.status_var.set("辅助线不能放在 SECTION 间空白区域")
            return
        self._apply_edit(lambda edits: edits.add(marker), "已添加")

    def click(self, x, y):
        if block_line_edit_if_locked(self.app, "选择或新增辅助线"):
            return
        if not self._editable():
            return
        app = self.app
        idx = self._nearest(x, y)
        if idx is not None:
            edits = app._auxiliary_edits
            rows = edits.lines
            self._drag_owner = (vars(app).get("project"), vars(app).get("current_page"),
                                vars(app).get("image"), edits, rows, idx, rows[idx])
            app._auxiliary_drag = (idx, None)
            return
        self.add(x, y)

    def delete_at_chip(self, x, y):
        """Click the visible [X] chip without modifying the PDIC marker rows."""
        scale = max(0.01, float(self.app.view_scale))
        px, py = x * scale, y * scale
        for left, top, right, bottom, index in getattr(
            self.app, "_auxiliary_delete_hitboxes", ()
        ):
            if left <= px <= right and top <= py <= bottom:
                self.delete_index(index)
                return True
        return False

    def delete_index(self, index: int) -> None:
        """Delete the explicitly bound auxiliary row without touching PDIC."""
        if self._editable():
            self._apply_edit(lambda edits: edits.delete(index), "已删除")

    def _delete_rendered_line(self, edits, marker, index):
        if (self.app._auxiliary_edits is edits and 0 <= index < len(edits.lines)
                and edits.lines[index] is marker):
            self.delete_index(index)

    def drag(self, x, y):
        app = self.app
        if block_line_edit_if_locked(app, "移动辅助线"):
            return
        active = app._auxiliary_drag
        if active is None:
            return
        if not self._owns_drag(active):
            self._reject_stale_drag()
            return
        marker = self._source_line(x, y)
        if marker is None:
            return
        if not stage_main_only_editor_draft_for_view(app):
            return
        if not self._owns_drag(active):
            self._reject_stale_drag()
            return
        app._auxiliary_drag = (active[0], marker)
        if not self._move_local_preview(active[0], marker):
            app.redraw()

    def release(self):
        app = self.app
        if block_line_edit_if_locked(app, "移动辅助线"):
            self._clear_drag()
            return
        active = app._auxiliary_drag
        if active is None:
            self._clear_drag()
            return
        if not self._owns_drag(active):
            self._reject_stale_drag()
            return
        self._clear_drag()
        if active[1] is None or not self._editable():
            return
        self._apply_edit(lambda edits: edits.move(active[0], active[1]), "已移动")

    def delete_at(self, x, y):
        if block_line_edit_if_locked(self.app, "删除辅助线"):
            return
        if not self._editable():
            return
        idx = self._nearest(x, y)
        if idx is None:
            return
        self._apply_edit(lambda edits: edits.delete(idx), "已删除")

    def undo(self, _event=None):
        app = self.app
        if not app.auxiliary_mode_var.get():
            return None
        if self._editable():
            self._apply_edit(lambda edits: edits.undo(), "已撤销")
        return "break"

    def _line_geometry(self, geometry, marker, scale):
        app = self.app
        _u, v = geometry.source_to_canonical(marker.x, marker.y)
        col = column_index_for_click(marker.x, geometry, marker.y)
        x0, x1 = canonical_headword_marker_span(
            geometry.column_starts[col],
            effective_overlay_column_width(geometry, col, app.settings.column_width),
            app.settings.right_ratio,
        )
        left = geometry.canonical_to_source(x0, v)
        right = geometry.canonical_to_source(x1, v)
        line = (left[0] * scale, left[1] * scale, right[0] * scale, right[1] * scale)
        handle = (marker.x * scale - 4, marker.y * scale - 4,
                  marker.x * scale + 4, marker.y * scale + 4)
        return line, handle, max(float(left[0]), float(right[0])) * scale, (
            (float(left[1]) + float(right[1])) * 0.5 * scale
        )

    def _chip_geometry(self, button, right_edge, line_y, scale):
        chip_width = max(1, button.winfo_reqwidth())
        chip_height = max(1, button.winfo_reqheight())
        max_y = float(self.app.image.height) * scale
        top_edge = max(0.0, min(max_y - chip_height, line_y))
        return (right_edge - chip_width, top_edge, right_edge, top_edge + chip_height)

    def _preview_style(self):
        app = self.app
        return (float(app.view_scale), app.settings.column_width, app.settings.right_ratio,
                app.settings.ocr_language, vars(app).get("appearance_mode"), app.image.height)

    def _move_local_preview(self, index, marker):
        """Move only a proven live auxiliary layer in an editor-free view.

        Full redraw remains authoritative when text widgets, Review or
        diagnostic/derived previews are present. The release path always
        uses the existing disk-first transaction.
        """
        app = self.app
        layer = self._preview_layer
        if layer is None:
            return False
        state = vars(app)
        if (state.get("review_window") is not None or state.get("entry_editor_bindings")
                or state.get("polygon_label_bindings")):
            return False
        try:
            if app._preprocess_mode_active() or not app.auxiliary_mode_var.get():
                return False
            for name in ("crop_preview_var", "ocr_crop_preview_var", "_layout_visualization_var"):
                flag = state.get(name)
                if flag is not None and flag.get():
                    return False
            canvas, image, edits, rows, geometry, style, records, item_ids = layer
            if (app.canvas is not canvas or app.image is not image
                    or app._auxiliary_edits is not edits or len(edits.lines) != len(rows)
                    or any(a is not b for a, b in zip(edits.lines, rows))
                    or app._get_cached_display_geometry() is not geometry
                    or self._preview_style() != style
                    or tuple(canvas.find_withtag("auxiliary-overlay")) != item_ids
                    or not 0 <= index < len(records)
                    or len(app._auxiliary_delete_hitboxes) != len(records)):
                return False
            line_id, handle_id, window_id, button = records[index]
            if (canvas.type(line_id) != "line" or canvas.type(handle_id) != "rectangle"
                    or canvas.type(window_id) != "window" or not button.winfo_exists()
                    or canvas.itemcget(window_id, "window") != str(button)
                    or button not in app.overlay_widgets
                    or app._auxiliary_delete_hitboxes[index][-1] != index):
                return False
            scale = style[0]
            line, handle, right_edge, line_y = self._line_geometry(geometry, marker, scale)
            box = self._chip_geometry(button, right_edge, line_y, scale)
            canvas.coords(line_id, *line)
            canvas.coords(handle_id, *handle)
            canvas.coords(window_id, box[2], box[1])
            app._auxiliary_delete_hitboxes[index] = (*box, index)
            return True
        except (tk.TclError, AttributeError, IndexError, TypeError, ValueError):
            self._preview_layer = None
            return False

    def redraw(self):
        self._preview_layer = None
        app = self.app
        if app.image is None:
            return
        edits = app._auxiliary_edits
        lines = edits.lines
        app._auxiliary_delete_hitboxes = []
        if not lines:
            return
        geometry = app._get_cached_display_geometry()
        scale = float(app.view_scale)
        preview = app._auxiliary_drag
        if preview is not None and not self._owns_drag(preview):
            self._clear_drag()
            preview = None
        records = []
        native_edit = type(app.canvas) is tk.Canvas and bool(app.auxiliary_mode_var.get())
        for i, marker in enumerate(lines):
            if preview and preview[0] == i and preview[1] is not None:
                marker = preview[1]
            line, handle, right_edge, line_y = self._line_geometry(geometry, marker, scale)
            line_id = app.canvas.create_line(
                *line, fill="#d97706", width=2, dash=(6, 3),
                tags=("auxiliary-overlay",),
            )
            handle_id = None
            if app.auxiliary_mode_var.get():
                handle_id = app.canvas.create_rectangle(
                    *handle, fill="#ffffff", outline="#d97706",
                    tags=("auxiliary-overlay",),
                )
            # A native Tk Button shares font/colours/cursor/tooltip with
            # headword [X]. Its cursor is hand2 only while hovered; on leaving
            # Tk restores the normal canvas cursor automatically.
            # Keep the widget in overlay_widgets for app.redraw cleanup.
            button = create_overlay_delete_button(
                app.canvas,
                command=lambda index=i, source=edits, row=lines[i]:
                    self._delete_rendered_line(source, row, index),
                attach_tooltip=app._attach_tooltip,
                tooltip="点击删除该辅助线!",
                ocr_language=app.settings.ocr_language,
                kind="auxiliary",
            )
            app.overlay_widgets.append(button)
            # Same chip geometry and hitbox for full and local rendering.
            box = self._chip_geometry(button, right_edge, line_y, scale)
            app._auxiliary_delete_hitboxes.append((*box, i))
            window_id = app.canvas.create_window(
                box[2], box[1], window=button, anchor="ne",
                tags=("auxiliary-overlay", "auxiliary-delete"),
            )
            if native_edit:
                records.append((line_id, handle_id, window_id, button))
        if native_edit:
            item_ids = tuple(item for row in records for item in row[:3])
            if all(item is not None for item in item_ids):
                self._preview_layer = (
                    app.canvas, app.image, edits, tuple(lines), geometry,
                    self._preview_style(), records, item_ids,
                )
