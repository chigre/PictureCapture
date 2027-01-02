"""PictureCaptureApp page_index actions and state: physical owner.

Original user-visible callbacks remain on the Tk shell with identical signatures.
Dependencies bind at each call, without importing heavyweight app.py.
"""
from __future__ import annotations

from .line_edit_lock import block_line_edit_if_locked

from .section_draft import ready_for_transition
from .settings.publication_guard import publish_page_bookmarks, publish_project_settings
from .review_initial_priority import review_foreground_crop_pending
from .page_metadata_timer import schedule_page_metadata_step
from ..proofreading.main_editor_sync import stage_main_only_editor_draft_for_view
from dataclasses import dataclass
from time import monotonic
from typing import Any, TYPE_CHECKING
from ..runtime.environment import casefold_lookup_scope
from ..preprocess.page_pixels import normalize_page_rgb as _native_normalize_page_rgb, normalize_owned_decoder_rgb
from PIL import Image as _NativeImage
from ..io.formats import (
    count_pdic_entries, count_ppp_regions,
    read_pdic as _canonical_read_pdic, read_ppp as _canonical_read_ppp,
)
from ..io.gui_io import read_pdic as _gui_read_pdic

if TYPE_CHECKING:
    import tkinter as tk

@dataclass(frozen=True)
class PageIndexDeps:
    """Live collaborators from the compatibility shell."""
    tk: object
    ttk: object
    font: object
    simpledialog: object
    Image: object
    Path: object
    _sorted_page_list_rows: object
    _fill_status_cell_style: object
    settings_path: object
    read_page_sections: object
    write_page_sections: object
    PageSection: object
    LayoutTransform: object
    normalize_page_rgb: object
    page_template_analysis_image: object
    derive_geometry: object
    effective_page_settings: object
    read_pdic: object
    pdic_path: object
    read_ppp: object
    visible_page_iids: object
    _natural_text_key: object


def _resize_sidebar_content(self, deps: PageIndexDeps, event: tk.Event | None = None) -> None:
    """Fill unused sidebar height while retaining scrolling when necessary."""
    tk = deps.tk
    canvas = self.__dict__.get("sidebar_canvas")
    sidebar = self.__dict__.get("sidebar")
    window = self.__dict__.get("_sidebar_window")
    if canvas is None or sidebar is None or window is None:
        return
    try:
        viewport_width = max(1, canvas.winfo_width())
        viewport_height = max(1, canvas.winfo_height())
        requested_height = max(1, sidebar.winfo_reqheight())
        canvas.itemconfigure(
            window,
            width=viewport_width,
            height=max(viewport_height, requested_height),
        )
        canvas.configure(scrollregion=canvas.bbox("all"))
    except tk.TclError:
        return


def _apply_page_list_display_columns(self, deps: PageIndexDeps, *, save: bool = True) -> None:
    """Apply optional Treeview columns while keeping 页面 permanently visible."""
    settings_path = deps.settings_path
    if not hasattr(self, "page_list"):
        return
    columns = ["bookmark", "page", "lined"]

    if getattr(self, "_page_column_vars", {}).get("illustrations") is None or self._page_column_vars["illustrations"].get():
        columns.append("illustrations")
    columns.append("section")
    if getattr(self, "_page_column_vars", {}).get("fill_status") is None or self._page_column_vars["fill_status"].get():
        columns.append("fill_status")
    self.page_list.configure(displaycolumns=tuple(columns))
    self.after_idle(self._fit_page_list_columns)
    if hasattr(self, "settings"):
        self.settings.page_list_show_lined = True
        self.settings.page_list_show_fill_status = "fill_status" in columns
        self.settings.page_list_show_illustrations = "illustrations" in columns
        if save and self.project is not None:
            try:
                publish_project_settings(self, self.project, self.settings,
                                         settings_path(self.project.root), label="页面列表显示参数")
            except Exception:
                # Display choices remain session-local when disk is uncertain.
                self.status_var.set("页面列表显示参数未确认保存；请核对磁盘配置。")
    self._schedule_page_cell_overlay_refresh()


def _page_list_configured(self, deps: PageIndexDeps, _event=None) -> None:
    """Refresh content-sized columns and visible overlays after resizing."""
    self._fit_page_list_columns()
    self._schedule_page_cell_overlay_refresh()


def _fit_page_list_columns(self, deps: PageIndexDeps) -> None:
    tk = deps.tk
    font = deps.font
    if not hasattr(self, "page_list"):
        return
    try:
        raw = self.page_list.cget("displaycolumns")
        visible = tuple(self.tk.splitlist(raw))
        if not visible or visible == ("#all",):
            visible = tuple(self.tk.splitlist(self.page_list.cget("columns")))
        if not visible:
            return
    except (tk.TclError, ValueError):
        return

    header_font = font.nametofont("TkHeadingFont")
    body_font = font.nametofont("TkDefaultFont")
    # Preserve content-sized page columns and horizontal scrolling.
    page_names = (
        page.stem for page in getattr(self.project, "images", ())
    ) if self.project else ()
    names = tuple(page_names)
    # Resizing the sidebar does not change the content-sized page column.
    # Invalidate on actual page names, font attributes or Tk scaling changes.
    width_key = (names, body_font.actual(), float(self.tk.call("tk", "scaling")))
    cached = self.__dict__.get("_page_name_width_cache")
    if cached is not None and cached[0] == width_key:
        page_width = cached[1]
    else:
        page_width = max((body_font.measure(name) for name in names), default=0) + 10
        self._page_name_width_cache = (width_key, page_width)
    base = {
        "bookmark": 25, "page": max(52, page_width),
        "section": 36, "lined": 36,
        "illustrations": 36, "fill_status": 68,
    }
    for column in visible:
        label = self._page_list_heading_labels.get(column, column)
        width = max(base.get(column, 60), header_font.measure(label) + 6)
        self.page_list.column(column, width=width, anchor="center", stretch=False)
    self._schedule_page_cell_overlay_refresh()


def _hide_page_list_section_heading_hint(self, deps: PageIndexDeps, _event=None) -> None:
    tk = deps.tk
    popup = getattr(self, "_page_list_section_heading_hint", None)
    if popup is not None:
        try:
            popup.destroy()
        except tk.TclError:
            pass
    self._page_list_section_heading_hint = None


def _page_list_section_heading_motion(self, deps: PageIndexDeps, event: tk.Event) -> None:
    """Show the SECTION edit hint only while the pointer is over its heading."""
    tk = deps.tk
    ttk = deps.ttk
    try:
        over_section = (
            self.page_list.identify_region(event.x, event.y) == "heading"
            and self._page_list_column_at(event.x) == "section"
        )
    except tk.TclError:
        over_section = False
    if not over_section:
        self._hide_page_list_section_heading_hint()
        return
    if getattr(self, "_page_list_section_heading_hint", None) is not None:
        return
    tip = tk.Toplevel(self.page_list)
    tip.wm_overrideredirect(True)
    tip.wm_geometry(f"+{event.x_root + 12}+{event.y_root + 18}")
    ttk.Label(
        tip,
        text="双击进入Section编辑模式",
        padding=(7, 4),
        relief="solid",
    ).pack()
    self._page_list_section_heading_hint = tip


def _page_list_right_click(self, deps: PageIndexDeps, event: tk.Event) -> str | None:
    """Right-click a heading to choose which optional list columns are visible."""
    tk = deps.tk
    if not hasattr(self, "page_list") or self.page_list.identify_region(event.x, event.y) != "heading":
        return None
    menu = tk.Menu(self, tearoff=False)
    self._apply_current_appearance(menu)
    bookmark_var = tk.BooleanVar(value=True)
    menu.add_checkbutton(label="●", variable=bookmark_var, state="disabled")
    page_var = tk.BooleanVar(value=True)
    menu.add_checkbutton(label="页面", variable=page_var, state="disabled")
    section_var = tk.BooleanVar(value=True)
    menu.add_checkbutton(label="区块", variable=section_var, state="disabled")
    menu.add_checkbutton(label="画线", state="disabled")
    menu.add_checkbutton(
        label="插图", variable=self._page_column_vars["illustrations"],
        command=lambda: self._apply_page_list_display_columns(save=True),
    )
    menu.add_checkbutton(
        label="填充状态", variable=self._page_column_vars["fill_status"],
        command=lambda: self._apply_page_list_display_columns(save=True),
    )
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        try: menu.grab_release()
        except tk.TclError: pass
    return "break"


def _schedule_owned_page_list_callback(self, job_attr, action, *, delay=None):
    """Coalesce within a live viewport, not across replacement projects."""
    tree = self.page_list
    project = self.__dict__.get("project")
    owner_attr = job_attr + "_owner"
    key = (id(tree), id(project))
    prior = self.__dict__.get(owner_attr)
    if getattr(self, job_attr, None) is not None and prior is not None and prior[0] == key:
        return
    owner = (key, object())
    job = None

    def owns_view():
        return (getattr(self, "page_list", None) is tree
                and self.__dict__.get("project") is project)

    def run():
        if (job is None or getattr(self, job_attr, None) != job
                or self.__dict__.get(owner_attr) is not owner):
            return
        setattr(self, job_attr, None)
        self.__dict__.pop(owner_attr, None)
        if owns_view():
            action(owns_view)

    job = self.after_idle(run) if delay is None else self.after(delay, run)
    self.__dict__[owner_attr] = owner
    setattr(self, job_attr, job)


def _schedule_page_cell_overlay_refresh(self, deps: PageIndexDeps) -> None:
    """Coalesce visible table colors, cell borders and thumbnails on idle."""
    if not hasattr(self, "page_list"):
        return
    def paint(owns_view) -> None:
        self._refresh_lined_cell_overlays()
        if not owns_view():
            return
        grid = self.__dict__.get("_page_index_grid")
        if grid is not None:
            grid.repaint(dark="dark" in str(getattr(self, "appearance_mode", "")).lower())
        if not owns_view():
            return
        previews = self.__dict__.get("_page_thumbnails")
        if previews is not None:
            previews.request_visible()

    _schedule_owned_page_list_callback(self, "_page_overlay_refresh_job", paint)


def _page_list_scroll(self, deps: PageIndexDeps, *args) -> None:
    self.page_list.yview(*args)
    self._schedule_page_cell_overlay_refresh()


def _page_list_hscroll(self, deps: PageIndexDeps, *args) -> None:
    self.page_list.xview(*args)
    self._schedule_page_cell_overlay_refresh()


def _page_list_yscroll(self, deps: PageIndexDeps, first: str, last: str) -> None:
    if hasattr(self, "page_scroll"):
        self.page_scroll.set(first, last)
    self._schedule_page_cell_overlay_refresh()


def _update_page_list_sort_headings(self, deps: PageIndexDeps) -> None:
    if not hasattr(self, "page_list"):
        return
    labels = getattr(self, "_page_list_heading_labels", {
        "bookmark": "🔖", "page": "页面", "section": "区块",
        "lined": "画线", "fill_status": "填充状态", "illustrations": "插图",
    })
    active = self._page_list_sort_column
    arrow = " ▼" if self._page_list_sort_descending else " ▲"
    for column, label in labels.items():
        self.page_list.heading(column, text=label + (arrow if column == active else ""))


def _snapshot_page_list_rows(tree, deps):
    """Read the live flat native index in one Tcl call, with legacy fallback."""
    tree_class = getattr(getattr(deps, "ttk", None), "Treeview", None)
    if (type(tree) is tree_class and "item" not in vars(tree)
            and "get_children" not in vars(tree) and tree.tk.wantobjects()):
        try:
            raw = tree.tk.call(
                "apply", (("widget",),
                           "set rows {}; foreach iid [$widget children {}] {"
                           "lappend rows [list $iid [$widget item $iid -values]]"
                           "}; return $rows"),
                str(tree),
            )
            if raw == "":
                return []
            if isinstance(raw, tuple):
                rows = []
                for iid, values in raw:
                    if type(iid) is not str or not (isinstance(values, tuple) or values == ""):
                        break
                    rows.append((iid, tuple(values)))
                else:
                    return rows
        except (deps.tk.TclError, TypeError, ValueError):
            pass
    return [(iid, tuple(tree.item(iid, "values"))) for iid in tree.get_children("")]


def _apply_page_list_sort(self, deps: PageIndexDeps, *, ensure_current_visible: bool = False) -> None:
    _sorted_page_list_rows = deps._sorted_page_list_rows
    if not hasattr(self, "page_list") or not self._page_list_sort_column:
        return
    tree = self.page_list
    project = self.__dict__.get("project")
    rows = _snapshot_page_list_rows(tree, deps)
    ordered = _sorted_page_list_rows(
        rows, self._page_list_sort_column, self._page_list_sort_descending
    )
    order = tuple(iid for iid, _values in ordered)
    def owns_view():
        return (self.__dict__.get("page_list") is tree
                and self.__dict__.get("project") is project)
    if not owns_view():
        return
    if order != tuple(iid for iid, _values in rows):
        tree.set_children("", *order)
        if not owns_view():
            return
        previews = self.__dict__.get("_page_thumbnails")
        reordered = getattr(previews, "rows_reordered", None)
        if callable(reordered) and getattr(previews, "tree", tree) is tree:
            reordered()
    # Keep the compact mirror in the authoritative sort order without
    # rebuilding rows or scrolling during background metadata refresh.
    mini = self.__dict__.get("workspace_mini_page_list")
    if mini is not None:
        try:
            mini_order = mini.get_children()
            if mini_order != order and set(mini_order) == set(order):
                mini.set_children("", *order)
            if ensure_current_visible and self.current_index >= 0:
                iid = str(self.current_index)
                if mini.exists(iid):
                    mini.see(iid)
        except deps.tk.TclError:
            pass
    self._update_page_list_sort_headings()
    self._schedule_page_cell_overlay_refresh()
    # Background metadata refreshes may re-sort the list many times.  Never
    # force the viewport back to the selected row in that path: doing so
    # makes mouse-wheel browsing snap back to the page the user clicked.
    # Only an explicit header sort asks to reveal the current page again.
    if ensure_current_visible and self.current_index >= 0:
        iid = str(self.current_index)
        if self.page_list.exists(iid):
            self.page_list.see(iid)
            self._center_page_list_iid(iid)


def _schedule_page_list_resort(self, deps: PageIndexDeps) -> None:
    if not self._page_list_sort_column or not hasattr(self, "page_list"):
        return
    def sort(owns_view):
        if owns_view() and self._page_list_sort_column:
            self._apply_page_list_sort(ensure_current_visible=False)
    _schedule_owned_page_list_callback(self, "_page_list_sort_job", sort, delay=80)


def _sort_page_list(self, deps: PageIndexDeps, column: str) -> None:
    tk = deps.tk
    if column not in {"bookmark", "page", "section", "lined", "fill_status", "illustrations"}:
        return
    if self._page_list_sort_column == column:
        self._page_list_sort_descending = not self._page_list_sort_descending
    else:
        self._page_list_sort_column = column
        self._page_list_sort_descending = False
    if self._page_list_sort_job is not None:
        try:
            self.after_cancel(self._page_list_sort_job)
        except tk.TclError:
            pass
        self._page_list_sort_job = None
    self._apply_page_list_sort(ensure_current_visible=True)


def _page_list_column_at(self, deps: PageIndexDeps, x: int) -> str | None:
    """Return the logical Treeview column under a display-space X coordinate."""
    token = str(self.page_list.identify_column(x) or "")
    try:
        display_index = int(token.lstrip("#")) - 1
    except ValueError:
        return None
    tree_class = getattr(getattr(deps, "ttk", None), "Treeview", None)
    if type(self.page_list) is tree_class:
        if display_index < 0:
            return None
        try:
            # Tk resolves named, numeric and reordered display columns.
            return str(self.page_list.column(token, "id")) or None
        except deps.tk.TclError:
            return None
    raw = self.page_list.cget("displaycolumns")
    display = tuple(self.tk.splitlist(raw))
    if not display or display == ("#all",):
        display = tuple(self.tk.splitlist(self.page_list.cget("columns")))
    return str(display[display_index]) if 0 <= display_index < len(display) else None


def _page_section_count_text(self, deps: PageIndexDeps, index: int) -> str:
    read_page_sections = deps.read_page_sections
    if not self.project or not (0 <= index < len(self.project.images)):
        return "0"
    try:
        return str(len(read_page_sections(self.project.images[index])))
    except (TypeError, ValueError, OSError, AttributeError):
        return "0"


def _set_page_section_count(self, deps: PageIndexDeps, index: int, count: int) -> None:
    """Set a page's explicit SECTION count, preserving bounds when count is unchanged."""
    Image = deps.Image
    read_page_sections = deps.read_page_sections
    write_page_sections = deps.write_page_sections
    PageSection = deps.PageSection
    LayoutTransform = deps.LayoutTransform
    normalize_page_rgb = deps.normalize_page_rgb
    page_template_analysis_image = deps.page_template_analysis_image
    derive_geometry = deps.derive_geometry
    effective_page_settings = deps.effective_page_settings
    if not self.project or not (0 <= index < len(self.project.images)):
        return
    count = max(0, min(10, int(count)))
    project = self.project
    page = project.images[index]
    current_index = self.current_index
    current_page = self.current_page
    current_image = self.image
    settings = self.settings

    def owns_request():
        return (self.project is project and 0 <= index < len(project.images)
                and project.images[index] == page
                and self.current_index == current_index
                and self.current_page == current_page and self.image is current_image
                and self.settings is settings)

    if index == self.current_index:
        if self.current_page == page and not stage_main_only_editor_draft_for_view(self):
            return
        if not ready_for_transition(self):
            return
    if not owns_request():
        return
    existing = read_page_sections(page)
    if not owns_request():
        return
    needs_geometry = count > 0 and len(existing) != count

    if index == self.current_index and self.current_page == page and self.image is not None:
        image_size = self.image.size
        if needs_geometry:
            geometry = self._get_cached_display_geometry()
        effective_settings = effective_page_settings(self.settings, image_size, index)
    else:
        with Image.open(page) as opened:
            if Image is _NativeImage and normalize_page_rgb is _native_normalize_page_rgb:
                image = normalize_owned_decoder_rgb(opened, normalize_page_rgb)
            else:
                image = normalize_page_rgb(opened)
        try:
            image_size = image.size
            effective_settings = effective_page_settings(self.settings, image_size, index)
            if needs_geometry:
                analysis_image = page_template_analysis_image(image, effective_settings, index)
                try:
                    geometry = derive_geometry(analysis_image, effective_settings)
                finally:
                    if analysis_image is not image:
                        analysis_image.close()
        finally:
            image.close()

    if not owns_request():
        return
    if count == 0:
        sections: list[PageSection] = []
    elif len(existing) == count:
        sections = existing
    else:
        span = max(1, int(geometry.bottom) - int(geometry.top))
        bounds = [
            round(int(geometry.top) + span * item / count)
            for item in range(count + 1)
        ]
        sections = [
            PageSection(bounds[item], max(bounds[item] + 1, bounds[item + 1]))
            for item in range(count)
        ]

    transform = LayoutTransform(
        str(getattr(effective_settings, "layout_transform", "identity") or "identity")
    )
    canonical_width, canonical_height = transform.canonical_size(image_size)
    if not owns_request():
        return
    write_page_sections(
        page, sections,
        canonical_width=canonical_width,
        canonical_height=canonical_height,
        layout_transform=transform.kind,
    )
    # Disk publication belongs to the captured page. A subsequent navigation
    # or project switch owns its own UI and must not be overwritten.
    if not owns_request():
        return
    iid = str(index)
    if hasattr(self, "page_list") and self.page_list.exists(iid):
        self.page_list.set(iid, "section", str(count))
        if self._page_list_sort_column == "section":
            self._schedule_page_list_resort()

    if not owns_request():
        return
    if index == self.current_index and self.current_page == page:
        self.page_sections = list(sections)
        self._sort_entries_reading_order()
        self._set_section_editing(count > 0)
        self.redraw()
        from .review_structural_redraw import refresh_review_order_after_sections
        refresh_review_order_after_sections(self)
        if count > 0:
            self.status_var.set(
                f"SECTION 编辑：当前页 {count} 个；拖动虚线定位Section，双击左键确认并退出编辑。"
            )
        else:
            self.status_var.set("当前页 SECTION 已关闭（Section = 0）")
        return

    self._pending_section_editor_index = index if count > 0 else None
    self._request_page_load(index, force=True)


def _edit_page_section_index(self, deps: PageIndexDeps, index: int) -> None:
    """Shared SECTION entry path for the 域 double-click and 区 shortcut."""
    if block_line_edit_if_locked(self, "编辑Section线"):
        return
    simpledialog = deps.simpledialog
    read_page_sections = deps.read_page_sections
    if self._preprocess_mode_active():
        self.status_var.set("预处理模式中：SECTION 编辑已锁定。")
        return
    if not self.project or not (0 <= index < len(self.project.images)):
        self.status_var.set("请先打开词典页面，再编辑 Section 区域")
        return
    if index == self.current_index and self._section_editing:
        self._finish_section_editing()
        return
    page = self.project.images[index]
    current_count = len(read_page_sections(page))
    count = simpledialog.askinteger(
        "Section",
        f"{page.name}\nSection 数量（0 = 关闭；1–10 = 启用）：\n\n"
        "确认后：拖动虚线定位Section，双击左键确认并退出编辑。",
        parent=self, initialvalue=current_count, minvalue=0, maxvalue=10,
    )
    if count is None:
        return
    if count > 0 and index == self.current_index:
        # SECTION drag, polygon edit and auxiliary-line edit are separate
        # pointer modes. Do not leave an old edit mode intercepting drags.
        if self.polygon_draw_var.get():
            self.toggle_polygon_drawing()
        if self.auxiliary_mode_var.get():
            self.auxiliary_mode_var.set(False)
            self.toggle_auxiliary_mode()
    self._set_page_section_count(index, count)


def toggle_current_page_section_editing(self, deps: PageIndexDeps) -> None:
    """Toggle the same current-page editor as double-clicking 域."""
    self._edit_page_section_index(self.current_index)


def _page_list_section_double_click(self, deps: PageIndexDeps, event: tk.Event) -> str | None:
    """Edit the page-level Section count directly from the page list."""
    if self._preprocess_mode_active():
        self.status_var.set("预处理模式中：SECTION 编辑已锁定。")
        return "break"
    if self.page_list.identify_region(event.x, event.y) != "cell":
        return None
    if self._page_list_column_at(event.x) != "section":
        return None
    iid = self.page_list.identify_row(event.y)
    if not iid or not self.project:
        return "break"
    try:
        index = int(iid)
    except (TypeError, ValueError):
        return "break"
    self._edit_page_section_index(index)
    return "break"


def _bookmark_stems(self, deps: PageIndexDeps) -> set[str]:
    settings = self.__dict__.get("settings")
    return {
        str(stem) for stem in getattr(settings, "page_bookmarks", [])
        if str(stem).strip()
    }


def _page_list_bookmark_click(self, deps: PageIndexDeps, event: tk.Event) -> str | None:
    """Toggle only the bookmark cell; never swallow ordinary page clicks."""
    settings_path = deps.settings_path
    _natural_text_key = deps._natural_text_key
    # This handler is bound to every left click on the Treeview. Determine
    # whether the click actually targets the bookmark column *before*
    # applying the preprocess read-only guard. Otherwise returning "break"
    # in preprocess mode suppresses Treeview selection on the 页面 column and
    # makes the page list appear frozen while analysis is running.
    if self.page_list.identify_region(event.x, event.y) != "cell":
        return None
    if self.page_list.identify_column(event.x) != "#1":
        return None
    if self._preprocess_mode_active():
        self.status_var.set("预处理模式中：仅保留页面浏览，不修改书签或其他项目数据。")
        return "break"
    iid = self.page_list.identify_row(event.y)
    if not iid or not self.project:
        return "break"
    try:
        index = int(iid)
        stem = self.project.images[index].stem
    except (TypeError, ValueError, IndexError):
        return "break"
    bookmarks = self._bookmark_stems()
    if stem in bookmarks:
        bookmarks.remove(stem)
    else:
        bookmarks.add(stem)
    project = self.project
    try:
        publish_page_bookmarks(self, project, sorted(bookmarks, key=_natural_text_key),
                               settings_path(project.root))
    except (OSError, RuntimeError, ValueError):
        self.status_var.set("页面书签未确认保存；保留原书签，请核对磁盘配置。")
        return "break"
    self._update_page_row(index)
    return "break"


def jump_to_bookmark(self, deps: PageIndexDeps, direction: int) -> None:
    """Jump to the nearest bookmarked page before or after this page."""
    if not self.project or self.current_index < 0:
        return
    bookmarks = self._bookmark_stems()
    pages = self.project.images
    if bookmarks:
        # Search outward in project order, not the sorted Treeview order.
        # Stop at the nearest match without building two index lists.
        indices = (
            range(min(self.current_index, len(pages)) - 1, -1, -1)
            if direction < 0 else
            range(self.current_index + 1, len(pages))
        )
        for index in indices:
            if pages[index].stem in bookmarks:
                self._request_page_load(index)
                return
    self.status_var.set("当前页之前没有书签" if direction < 0 else "当前页之后没有书签")


def _center_page_list_iid(self, deps: PageIndexDeps, iid: str) -> None:
    """Place one page row as close as possible to the vertical viewport center."""
    tk = deps.tk
    try:
        tree = self.__dict__.get("page_list")
        if tree is None:
            return
        project = self.__dict__.get("project")
        generation = self.__dict__.get("_page_meta_generation")
        selected_page = self.__dict__.get("current_index")
        selected_path = self.__dict__.get("current_page")

        def owns_view():
            return (self.__dict__.get("page_list") is tree
                    and self.__dict__.get("project") is project
                    and self.__dict__.get("_page_meta_generation") == generation
                    and self.__dict__.get("current_index") == selected_page
                    and self.__dict__.get("current_page") == selected_path)

        tree.update_idletasks()
        # Idle callbacks can open another project or navigate to another page.
        # Even an identical iid does not transfer the previous scroll intent.
        if not owns_view():
            return
        # Query the live order after idle callbacks, which can sort or rebuild
        # the page index. Keep the potentially large child list inside Tcl.
        try:
            result = tree.tk.call(
                "apply", (("widget", "iid"),
                          "set rows [$widget children {}]; list [llength $rows] [lsearch -exact $rows $iid]"),
                str(tree), iid,
            )
            count, position = map(int, tree.tk.splitlist(result))
        except (AttributeError, ValueError, tk.TclError):
            children = tuple(tree.get_children(""))
            count, position = len(children), children.index(iid)
        if not owns_view() or count <= 0 or position < 0:
            return
        first, last = tree.yview()
        visible_fraction = max(0.0, min(1.0, float(last) - float(first)))
        if visible_fraction <= 0.0:
            return
        row_center = (position + 0.5) / count
        target = row_center - visible_fraction / 2.0
        max_start = max(0.0, 1.0 - visible_fraction)
        if not owns_view():
            return
        tree.yview_moveto(max(0.0, min(max_start, target)))
        if owns_view():
            self._schedule_page_cell_overlay_refresh()
    except (AttributeError, ValueError, tk.TclError):
        return


def _set_page_list_selection(self, deps: PageIndexDeps, index: int, *, ensure_visible: bool = True) -> None:
    """Synchronize the Treeview to exactly one page iid.

    Programmatic page changes must replace, not accumulate, Treeview
    selection.  A stale first selected iid can otherwise be replayed by a
    later ``<<TreeviewSelect>>`` callback after sorting.
    """
    if self.__dict__.get("page_list") is None:
        return
    tree = self.page_list
    project = self.__dict__.get("project")
    generation = self.__dict__.get("_page_meta_generation")
    current = self.__dict__.get("current_index")
    iid = str(index)

    def owns_view():
        return (self.__dict__.get("page_list") is tree
                and self.__dict__.get("project") is project
                and self.__dict__.get("_page_meta_generation") == generation
                and self.__dict__.get("current_index") == current)

    if not tree.exists(iid):
        return
    selected = tuple(tree.selection())
    stale = tuple(value for value in selected if value != iid)
    if stale and owns_view():
        tree.selection_remove(*stale)
    if iid not in selected and owns_view():
        tree.selection_set(iid)
    if not owns_view():
        return
    if tree.focus() != iid and owns_view():
        tree.focus(iid)
    if ensure_visible and owns_view():
        tree.see(iid)
        if owns_view():
            self._center_page_list_iid(iid)


def _clear_lined_cell_overlays(self, deps: PageIndexDeps) -> None:
    tk = deps.tk
    for mapping_name in ("_page_lined_overlays", "_page_fill_status_overlays"):
        mapping = self.__dict__.get(mapping_name, {})
        for widget in mapping.values():
            try:
                widget.destroy()
            except tk.TclError:
                pass
        mapping.clear()


def _visible_page_list_iids(self, deps: PageIndexDeps) -> list[str]:
    """Shared viewport scanner for semantic cell overlays and thumbnails."""
    visible_page_iids = deps.visible_page_iids
    return visible_page_iids(self.page_list) if hasattr(self, "page_list") else []


def _refresh_lined_cell_overlays(self, deps: PageIndexDeps) -> None:
    """Reconcile status-cell labels for visible rows; grid paints afterwards."""
    tk = deps.tk
    _fill_status_cell_style = deps._fill_status_cell_style
    if not hasattr(self, "page_list"):
        return
    visible_iids = self._visible_page_list_iids()
    if not visible_iids:
        self._clear_lined_cell_overlays()
        return
    tree = self.page_list

    def sync(mapping_name, wanted):
        # Only retain labels whose tree, page index and semantic colors/text
        # still match. A changed style gets a fresh light-theme baseline.
        mapping = self.__dict__.setdefault(mapping_name, {})
        for index, label in tuple(mapping.items()):
            target = wanted.get(index)
            if (target is None or label.master is not tree
                    or not label.winfo_exists()
                    or getattr(label, "_pc_page_status_spec", None) != target[0]):
                try:
                    label.destroy()
                except tk.TclError:
                    pass
                mapping.pop(index, None)
        for index, (spec, bbox) in wanted.items():
            label = mapping.get(index)
            if label is None:
                text, bg, fg = spec
                label = tk.Label(tree, text=text, bg=bg, fg=fg,
                                 bd=0, highlightthickness=0, anchor="w", padx=4, pady=0)
                label.bind("<Button-1>", lambda _e, i=index: self._select_page_from_lined_overlay(i))
                label.bind("<MouseWheel>", self._list_mousewheel)
                label._pc_page_status_spec = spec
                mapping[index] = label
            if getattr(label, "_pc_page_status_bbox", None) != bbox:
                x, y, width, height = bbox
                label.place(x=x, y=y, width=width, height=height)
                label._pc_page_status_bbox = bbox
            # New labels previously stacked above existing siblings. Retain
            # that order for reused labels without rebuilding their bindings.
            label.lift()

    lined, fill = {}, {}
    for iid in visible_iids:
        try:
            index = int(iid)
        except (TypeError, ValueError):
            continue
        if index in self._word_fill_mismatch_pages:
            bbox = tree.bbox(iid, "lined")
            if bbox:
                lined[index] = ((str(tree.set(iid, "lined")), "#f8d7da", "#6b1f25"), tuple(bbox))
        if self.project:
            text = str(tree.set(iid, "fill_status") or "")
            style = _fill_status_cell_style(text)
            if style is not None:
                bbox = tree.bbox(iid, "fill_status")
                if bbox:
                    bg, fg = style
                    fill[index] = ((text, bg, fg), tuple(bbox))
    sync("_page_lined_overlays", lined)
    sync("_page_fill_status_overlays", fill)
    if self.project:
        self._apply_current_appearance(tree)


def _page_metadata(self, deps: PageIndexDeps, index: int) -> str:
    read_pdic = deps.read_pdic
    pdic_path = deps.pdic_path
    if not self.project or not (0 <= index < len(self.project.images)):
        return ""
    page = self.project.images[index]
    if index == self.current_index and self.current_page == page:
        return str(len(self.entries))
    try:
        path = pdic_path(page)
        # The real app binds the GUI forwarding reader, not the formats
        # callable. A page-list count needs only validated PDIC records,
        # not Entry allocation or classification sidecar matching. Keep
        # explicitly injected readers for compatibility adapters.
        count = (
            count_pdic_entries(path)
            if read_pdic is _canonical_read_pdic or read_pdic is _gui_read_pdic
            else len(read_pdic(path))
        )
        return str(count)
    except (OSError, ValueError):
        return "0"


def _page_illustration_count_text(self, deps: PageIndexDeps, index: int) -> str:
    """Return the effective PPP region count for one page, blank for zero.

    The current page uses the in-memory polygon list so manual additions and
    deletions are reflected immediately without disk I/O. Other pages are
    read lazily during the existing metadata refresh; no page image pixels
    are opened or decoded for this column.
    """
    read_ppp = deps.read_ppp
    if not self.project or not (0 <= index < len(self.project.images)):
        return ""
    current_index = self.__dict__.get("current_index", -1)
    current_page = self.__dict__.get("current_page")
    page = self.project.images[index]
    if index == current_index and current_page == page:
        count = len(self.__dict__.get("polygons", []))
    else:
        try:
            path = self._ppp_read_path(page)
            count = count_ppp_regions(path) if read_ppp is _canonical_read_ppp else len(read_ppp(path))
        except (AttributeError, OSError, TypeError, ValueError):
            count = 0
    return str(count) if count > 0 else ""


def _update_page_row(self, deps: PageIndexDeps, index: int) -> None:
    Path = deps.Path
    if not self.project or not hasattr(self, "page_list") or not (0 <= index < len(self.project.images)):
        return
    project = self.project
    page = project.images[index]
    tree = self.page_list
    mini = self.__dict__.get("workspace_mini_page_list")
    generation = self.__dict__.get("_page_meta_generation")
    iid = str(index)

    def owns_row():
        return (getattr(self, "project", None) is project
                and getattr(self, "page_list", None) is tree
                and self.__dict__.get("_page_meta_generation") == generation
                and 0 <= index < len(project.images)
                and project.images[index] == page and tree.exists(iid))
    if not tree.exists(iid):
        return
    old_values = tuple(tree.item(iid, "values"))
    section = self._page_section_count_text(index)
    lined = self._page_metadata(index)
    fill_status = self._word_fill_status_text(index)
    illustrations = self._page_illustration_count_text(index)
    try:
        stem = page.stem
    except AttributeError:
        stem = Path(str(page.name)).stem
    page_stem = str(stem)
    bookmark = "●" if page_stem in self._bookmark_stems() else ""
    # Metadata collaborators may enter an alternate project or reseed the
    # list. Never publish an old page's values into the same numeric IID.
    if not owns_row():
        return
    new_values = (bookmark, page_stem, section, lined, fill_status, illustrations)
    changed = tuple(map(str, old_values)) != new_values
    if changed:
        tree.item(iid, values=new_values)
    if not owns_row():
        return
    # Never acquire a replacement mini tree after reading the old page.
    if (mini is not None and self.__dict__.get("workspace_mini_page_list") is mini
            and mini.exists(iid)):
        if changed or tuple(map(str, mini.item(iid, "values"))) != new_values:
            if not owns_row():
                return
            if self.__dict__.get("workspace_mini_page_list") is mini and mini.exists(iid):
                mini.item(iid, values=new_values)
    if not owns_row():
        return
    active_column = self._page_list_sort_column
    if active_column:
        new_index = {
            "bookmark": 0, "page": 1, "section": 2, "lined": 3,
            "fill_status": 4, "illustrations": 5,
        }.get(active_column, 1)
        if len(old_values) >= 6:
            old_mapping = {
                "bookmark": 0, "page": 1, "section": 2, "lined": 3,
                "fill_status": 4, "illustrations": 5,
            }
        elif len(old_values) >= 5:
            old_mapping = {"bookmark": 0, "page": 1, "lined": 2, "fill_status": 3, "illustrations": 4}
        else:
            old_mapping = {"page": 0, "lined": 1, "fill_status": 2, "illustrations": 3}
        old_index = old_mapping.get(active_column, 0)
        old_value = old_values[old_index] if old_index < len(old_values) else ""
        new_value = new_values[new_index]
        if str(old_value) != str(new_value):
            self._schedule_page_list_resort()
    # Metadata for offscreen rows must still update both row models, but
    # cannot alter a visible status overlay, cell border or thumbnail.
    # Scroll, sort and configure callbacks independently repaint the new
    # viewport. A mapped native tree must also report a currently laid-out
    # row before an empty bbox can prove that an item is offscreen; otherwise
    # retain the existing conservative refresh for unlaid-out/test widgets.
    if not owns_row():
        return
    tree_class = getattr(getattr(deps, "ttk", None), "Treeview", None)
    if tree_class is not None and isinstance(tree, tree_class):
        try:
            if (tree.winfo_ismapped() and not tree.bbox(iid)
                    and tree.identify_row(tree.winfo_height() // 2)):
                return
        except deps.tk.TclError:
            pass
    self._schedule_page_cell_overlay_refresh()


def _refresh_page_metadata_step(self, deps: PageIndexDeps, generation: int, start: int) -> None:
    if generation != self._page_meta_generation or not self.project:
        return
    # Metadata reads can be slow on large or network-backed projects. A
    # row-count limit alone still lets consecutive callbacks consume all Tk
    # time before mouse input, Review jobs or idle geometry can be serviced.
    # While the first ordinary or focused Review crop is in flight, give
    # its editor delivery priority over the background page inventory. Keep
    # making progress (one row per callback) rather than pausing it;
    # on first editor, failed/cancelled worker or close, resume the
    # original generation at the normal budget.
    review = self.__dict__.get("review_window")
    worker_active = getattr(self, "_ui_worker_key_active", None)
    interactive = review_foreground_crop_pending(review, worker_active)
    project = self.project
    job_at_start = self.__dict__.get("_page_meta_job")
    timer_at_start = self.__dict__.get("_page_meta_timer_owner")
    deadline = monotonic() + (0.002 if interactive else 0.006)
    limit = min(len(project.images), start + (1 if interactive else 8))
    next_index = start
    state = self.__dict__.get("_page_meta_directory_index")
    if start == 0 or state is None or state[0] != generation:
        state = (generation, {})
        self._page_meta_directory_index = state
    try:
        with casefold_lookup_scope(state[1]):
            while (next_index < min(limit, len(project.images))
                   and generation == self._page_meta_generation
                   and self.project is project
                   and self.__dict__.get("_page_meta_directory_index") is state
                   and self.__dict__.get("_page_meta_timer_owner") is timer_at_start):
                self._update_page_row(next_index)
                next_index += 1
                if monotonic() >= deadline:
                    break
        if (generation == self._page_meta_generation and self.project is project
                and self.__dict__.get("_page_meta_directory_index") is state
                and self.__dict__.get("_page_meta_job") == job_at_start
                and self.__dict__.get("_page_meta_timer_owner") is timer_at_start):
            if next_index < len(project.images):
                schedule_page_metadata_step(
                    self, generation, next_index,
                    delay=48 if interactive else 12, state=state,
                )
                return
            self._page_meta_job = None
            self._page_meta_timer_owner = None
    except BaseException:
        if self.__dict__.get("_page_meta_directory_index") is state:
            self.__dict__.pop("_page_meta_directory_index", None)
        raise
    if self.__dict__.get("_page_meta_directory_index") is state:
        self.__dict__.pop("_page_meta_directory_index", None)


def _refresh_page_quality_colors(self, deps: PageIndexDeps) -> None:
    """Refresh the lightweight '画线' state without reading OCR confidence caches."""
    tk = deps.tk
    if not self.project:
        return
    self._page_meta_generation += 1
    self.__dict__.pop("_page_meta_directory_index", None)
    generation = self._page_meta_generation
    if self._page_meta_job:
        try: self.after_cancel(self._page_meta_job)
        except tk.TclError: pass
    schedule_page_metadata_step(self, generation, 0)



def _list_mousewheel(self, event: tk.Event, *, deps: dict[str, Any]) -> str:
    self.page_list.yview_scroll((-1 if event.delta > 0 else 1) * 3, "units")
    self._schedule_page_cell_overlay_refresh()
    return "break"


def _select_page_from_lined_overlay(self, index: int, *, deps: dict[str, Any]) -> None:
    if not self.project or not (0 <= index < len(self.project.images)):
        return
    # Overlay labels sit above Treeview cells, so navigate directly instead
    # of synthesizing a delayed TreeviewSelect event.
    if index != self.current_index:
        self._request_page_load(index)
    else:
        self._set_page_list_selection(index, ensure_visible=True)
