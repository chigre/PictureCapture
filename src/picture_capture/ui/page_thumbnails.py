"""Read-only, viewport-virtualized page-index thumbnails.

The original Treeview iid is the page's project index.  The native #0 tree
column owns each preview, so sorting/moving rows cannot detach its image.
Only rows in the viewport hold Tk PhotoImages. All pages are progressively
cached as derived PNGs within the project's _PictureCapture working directory.
The cache is disposable, never a modification to original scans.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator, Mapping
from contextlib import closing, nullcontext
from copy import copy
import os
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk
from typing import Any

from PIL import Image, ImageTk

from picture_capture.persistence.configuration_scope import configuration_write_scope
from picture_capture.persistence.project_storage import settings_path
from picture_capture.thumbnail.cache import DeferredThumbnailNames
from picture_capture.thumbnail.tasks import ThumbnailResult, ThumbnailTasks, release_collected_thumbnail
from .review_initial_priority import review_foreground_crop_pending
from .settings.publication_guard import (
    mark_project_publication_uncertain, project_publication_warning,
)


DEFAULT_THUMBNAIL_WIDTH = 80
MIN_THUMBNAIL_WIDTH = 40
MAX_THUMBNAIL_WIDTH = 120
THUMBNAIL_STEP = 10
PHOTO_CACHE_LIMIT = 96
_WARM_PROBE_BUDGET = 32
_NATIVE_THUMBNAIL_PHOTO = ImageTk.PhotoImage


def normalized_thumbnail_width(value: object) -> int:
    """Normalize old, corrupted or manually edited settings safely."""
    try:
        width = int(value)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_THUMBNAIL_WIDTH
    return max(MIN_THUMBNAIL_WIDTH, min(MAX_THUMBNAIL_WIDTH, width))


def preview_bounds(width: int) -> tuple[int, int]:
    """Keep the full source aspect ratio inside this bounding rectangle."""
    width = normalized_thumbnail_width(width)
    # Cache masters have a strict 120px longest side; avoid oversized UI rows.
    return width, min(120, round(width * 1.4))


def visible_page_iids(tree: ttk.Treeview) -> list[str]:
    """Sample visible rows, skipping only confirmed interior row pixels.

    Preserve the original 8-pixel grid and final-pixel probe. An unavailable,
    invalid or unlaid-out bbox must not terminate discovery after scrolling.
    Work remains bounded by viewport height, not the number of project pages.
    """
    try:
        height = max(1, int(tree.winfo_height()))
        seen: set[str] = set()
        visible: list[str] = []
        y = 0
        bbox = getattr(tree, "bbox", None)
        while y < height:
            iid = str(tree.identify_row(y) or "")
            next_y = y + 8
            if iid and iid not in seen:
                seen.add(iid)
                visible.append(iid)
                if bbox is not None:
                    try:
                        bounds = bbox(iid)
                        if bounds:
                            top, row_height = int(bounds[1]), int(bounds[3])
                            bottom = top + row_height
                            if top <= y < bottom:
                                next_y = max(next_y, ((bottom + 7) // 8) * 8)
                    except (tk.TclError, AttributeError, IndexError, TypeError, ValueError):
                        pass
            elif not iid and visible and isinstance(tree, ttk.Treeview):
                # A native list at its end has no rows after the blank tail.
                # Keep the final-pixel probe below and the generic scan for
                # unlaid-out, non-native and not-at-end views.
                if tree.yview()[1] >= 1.0:
                    break
            y = next_y
        iid = str(tree.identify_row(height - 1) or "")
        if iid and iid not in seen:
            visible.append(iid)
        return visible
    except (tk.TclError, ValueError, TypeError):
        return []


def prioritized_page_indices(
    count: int, current_index: int, displayed_iids: list[str] | tuple[str, ...],
) -> list[int]:
    """First the viewed page, then the rows below it in the current sort.

    Pages above the active row follow afterward. No page is omitted even if
    the Treeview is still being built, is filtered, or contains invalid iids.
    """
    ordered: list[int] = []
    seen: set[int] = set()
    for raw in displayed_iids:
        try:
            index = int(raw)
        except (TypeError, ValueError):
            continue
        if 0 <= index < count and index not in seen:
            ordered.append(index)
            seen.add(index)
    ordered.extend(index for index in range(count) if index not in seen)
    if not ordered:
        return []
    pivot = ordered.index(current_index) if current_index in seen or current_index in ordered else 0
    return ordered[pivot:] + ordered[:pivot]


def _pending_priority_indices(count, current_index, displayed_iids, completed):
    """Build only unfinished indices, preserving the historical rotated order.

    A byte per page replaces the temporary full-page membership set. The
    pivot is observed even when that page has completed; omitted/invalid
    Treeview rows still fall back to project order before rotation.
    """
    if (type(count) is not int or count < 0 or type(current_index) is not int
            or type(completed) is not set):
        return [index for index in prioritized_page_indices(count, current_index, displayed_iids)
                if index not in completed]
    seen = bytearray(count)
    before, after = [], []
    destination = before
    remaining = count
    for raw in displayed_iids:
        try:
            index = int(raw)
        except (TypeError, ValueError):
            continue
        if not 0 <= index < count or seen[index]:
            continue
        seen[index] = 1
        remaining -= 1
        if index == current_index:
            destination = after
        if index not in completed:
            destination.append(index)
    if remaining:
        for index in range(count):
            if seen[index]:
                continue
            if index == current_index:
                destination = after
            if index not in completed:
                destination.append(index)
    if destination is before:
        return before
    after.extend(before)
    return after


def _thumbnail_photo(result, width, tree):
    """Upload private native pixels directly; preserve borrowed resize inputs."""
    image = result.image
    private = (type(result) is ThumbnailResult and result.owns_image
               and type(image) is Image.Image
               and ImageTk.PhotoImage is _NATIVE_THUMBNAIL_PHOTO)
    # The collected-result owner closes private pixels on every terminal path.
    # For an alternate decoder/result or photo factory, resize a private copy.
    with (nullcontext(image) if private else closing(image.copy())) as display:
        display.thumbnail(preview_bounds(width), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(display, master=tree)


class PageThumbnailController:
    """Small Tk-only presentation controller; never modifies page content."""

    def __init__(self, app: Any, tree: ttk.Treeview, host: ttk.Frame) -> None:
        self.app = app
        self.tree = tree
        self.width = DEFAULT_THUMBNAIL_WIDTH
        self.enabled_var = tk.BooleanVar(master=tree, value=False)
        self._photos: OrderedDict[tuple, ImageTk.PhotoImage] = OrderedDict()
        self._attached: dict[str, tuple] = {}
        self._refresh_job: str | None = None
        self._generation = 0
        self._tasks = ThumbnailTasks(workers=2)
        self._worker_pending: dict[int, tuple[int, tuple]] = {}
        self._worker_failures: dict[int, tuple] = {}
        self._poll_job: str | None = None
        self._poll_background = False
        self._visible_order: list[str] = []
        self._warm_job: str | None = None
        self._warm_cursor = 0
        self._warm_project_key: tuple | None = None
        self._warm_priority_key: tuple | None = None
        self._warm_order: list[int] = []
        self._warm_done: set[int] = set()
        self._cache_project_key: tuple | None = None
        self._cache_names: Mapping[str, str] = {}
        self._empty_view_retries = 0
        self.row = ttk.Frame(host, style="PC.Sidebar.TFrame")
        self.row.pack(fill="x", pady=(2, 3))
        self.toggle = ttk.Checkbutton(
            self.row, text="缩略图", variable=self.enabled_var,
            command=self._toggle,
        )
        self.toggle.pack(side="left")
        self.buttons: list[ttk.Button] = []
        for title, callback in (
            ("−", lambda: self._resize(-THUMBNAIL_STEP)),
            ("默", lambda: self._resize_to(DEFAULT_THUMBNAIL_WIDTH)),
            ("+", lambda: self._resize(THUMBNAIL_STEP)),
        ):
            button = ttk.Button(
                self.row, text=title, width=3, command=callback,
                style="PC.PageNav.TButton",
            )
            button.pack(side="left", padx=(2, 0))
            self.buttons.append(button)
        self.tree.heading("#0", text="缩略图", anchor="center")
        # Close on the Tk thread; no worker has a reference to Tk widgets.
        self.tree.bind("<Destroy>", self._on_tree_destroy, add="+")
        self.load_preferences()

    def _allowed(self) -> bool:
        return getattr(self.app, "workspace_mode", "正常") in {"正常", "最大"}

    def _visible_enabled(self) -> bool:
        return self._allowed() and bool(self.enabled_var.get())

    def _save(self, key: str, value: object) -> bool:
        settings = self.app.settings
        project = vars(self.app).get("project")
        if project is None:
            setattr(settings, key, value)
            return True
        if warning := project_publication_warning(self.app):
            status = vars(self.app).get("status_var")
            if status is not None:
                status.set(warning)
            return False
        replacing = False
        try:
            proposed = copy(settings)
            setattr(proposed, key, value)
            destination = settings_path(project.root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with configuration_write_scope(destination):
                descriptor, temp_name = tempfile.mkstemp(
                    prefix=".thumbnail-settings-", suffix=".tmp",
                    dir=str(destination.parent),
                )
                try:
                    os.close(descriptor)
                    staged = Path(temp_name)
                    proposed.to_json(staged)
                    expected = staged.read_bytes()
                    if (vars(self.app).get("project") is not project
                            or self.app.settings is not settings
                            or settings_path(project.root) != destination):
                        raise RuntimeError("项目已变化；已取消缩略图设置保存。")
                    if warning := project_publication_warning(self.app):
                        raise RuntimeError(warning)
                    replacing = True
                    os.replace(staged, destination)
                    if staged.exists() or destination.read_bytes() != expected:
                        raise RuntimeError("缩略图设置发布未通过字节核验。")
                finally:
                    try:
                        Path(temp_name).unlink(missing_ok=True)
                    except OSError:
                        # Temp cleanup must not reverse a confirmed publication.
                        pass
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            if replacing:
                reason = "缩略图设置保存未确认；请核对磁盘配置并重新加载项目。"
                mark_project_publication_uncertain(self.app, project, reason)
            else:
                reason = f"缩略图设置未保存，保留原设置：{exc}"
            status = vars(self.app).get("status_var")
            if status is not None:
                status.set(reason)
            return False
        setattr(settings, key, value)
        return True

    def _toggle(self) -> None:
        desired = bool(self.enabled_var.get())
        if not self._allowed() or not self._save("page_list_show_thumbnails", desired):
            self.enabled_var.set(bool(self.app.settings.page_list_show_thumbnails))
        self.apply()

    def _resize(self, delta: int) -> None:
        self._resize_to(self.width + delta)

    def _resize_to(self, width: int) -> None:
        if not self._visible_enabled():
            return
        width = normalized_thumbnail_width(width)
        if width == self.width:
            return
        if not self._save("page_list_thumbnail_size", width):
            return
        self.width = width
        self._clear_images()
        self.apply()

    def load_preferences(self) -> None:
        """Reload independent project preferences, not previous-project state."""
        self._clear_images()
        self._warm_cursor = 0
        self._warm_project_key = None
        self._warm_priority_key = None
        self._warm_order = []
        self._warm_done = set()
        self._retire_cache_names()
        settings = self.app.settings
        self.enabled_var.set(bool(getattr(settings, "page_list_show_thumbnails", False)))
        self.width = normalized_thumbnail_width(
            getattr(settings, "page_list_thumbnail_size", DEFAULT_THUMBNAIL_WIDTH),
        )
        self.apply()

    def on_mode_change(self) -> None:
        """Disable the whole control in 极简/紧凑; preserve saved preference."""
        self.apply()

    def apply(self) -> None:
        active = self._visible_enabled()
        allowed = self._allowed()
        self.toggle.configure(state="normal" if allowed else "disabled")
        for button in self.buttons:
            button.configure(
                state="normal" if active and (
                    button is self.buttons[1] or (
                        button is self.buttons[0] and self.width > MIN_THUMBNAIL_WIDTH
                    ) or (
                        button is self.buttons[2] and self.width < MAX_THUMBNAIL_WIDTH
                    )
                ) else "disabled",
            )
        self.tree.configure(show="tree headings" if active else "headings")
        self.tree.column(
            "#0", width=self.width + 26, minwidth=self.width + 26,
            stretch=False, anchor="center",
        )
        height = preview_bounds(self.width)[1] + 8 if active else 26
        ttk.Style(self.tree).configure("PC.Treeview", rowheight=height)
        if not active:
            self._clear_images()
        else:
            self.request_visible()
            self._schedule_warm_cache()
        if hasattr(self.app, "_schedule_page_cell_overlay_refresh"):
            self.app._schedule_page_cell_overlay_refresh()

    def _on_tree_destroy(self, event: tk.Event) -> None:
        if event.widget is self.tree:
            self.close()

    def close(self) -> None:
        """Stop scheduling work without waiting for large scan decoding."""
        self._retire_cache_names()
        self._clear_images(drain_retired=False)
        self._tasks.shutdown()

    def _clear_images(self, *, drain_retired: bool = True) -> None:
        """Invalidate Tk-only images and ignore obsolete async completions."""
        self._generation += 1
        self._empty_view_retries = 0
        self._tasks.cancel_pending()
        self._worker_pending.clear()
        self._worker_failures.clear()
        for name in ("_refresh_job", "_poll_job"):
            self._retire_timer(name)
        for iid in tuple(self._attached):
            try:
                if self.tree.exists(iid):
                    self.tree.item(iid, image="", text="")
            except tk.TclError:
                pass
        self._attached.clear()
        self._photos.clear()
        self._visible_order = []
        # A disabled thumbnail pane still owns up to two running/queued
        # results. Drain their private pixels without starting new work.
        # Destruction instead transfers cleanup to task shutdown.
        if drain_retired and self._tasks.active:
            self._schedule_poll()

    @staticmethod
    def _source_token(path: Path) -> tuple:
        """Fast identity check on Tk thread: no source image decode or hashing."""
        stat = path.stat()
        return (
            str(path.resolve()), int(stat.st_dev), int(stat.st_ino),
            int(stat.st_size), int(stat.st_mtime_ns), int(stat.st_ctime_ns),
        )

    def _retire_cache_names(self) -> None:
        names = self._cache_names
        if isinstance(names, DeferredThumbnailNames):
            names.cancel()
        self._cache_project_key = None
        self._cache_names = {}

    def _cache_names_for_project(self) -> Mapping[str, str]:
        """Collision-safe filenames computed once per image-set identity."""
        project = getattr(self.app, "project", None)
        if project is None:
            self._retire_cache_names()
            return self._cache_names
        key = (str(project.root), id(project), id(project.images), len(project.images))
        if key != self._cache_project_key:
            self._retire_cache_names()
            self._cache_names = DeferredThumbnailNames(project.images)
            self._cache_project_key = key
        return self._cache_names

    def _current_project_id(self) -> tuple | None:
        project = getattr(self.app, "project", None)
        if project is None:
            return None
        return (str(project.root), id(project), len(project.images))

    def _view_key(self, index: int) -> tuple | None:
        project = getattr(self.app, "project", None)
        if project is None or not 0 <= index < len(project.images):
            return None
        try:
            return (self._current_project_id(), self._source_token(Path(project.images[index])), self.width)
        except (OSError, TypeError, ValueError):
            return None

    def _retire_timer(self, name: str) -> None:
        """Revoke dispatch authority before asking Tcl to cancel a timer."""
        job = getattr(self, name, None)
        setattr(self, name, None)
        setattr(self, name + "_owner", None)
        if job is not None:
            try:
                self.app.after_cancel(job)
            except tk.TclError:
                pass

    def _register_timer(self, name, callback, delay=None) -> bool:
        """Publish a replacement only after registration succeeds.

        An already queued callback or a reused Tcl handle cannot retire
        the new timer. A refused replacement leaves the old observer live.
        """
        old = getattr(self, name, None)
        owner = object()
        owner_name = name + "_owner"
        job = None

        def run():
            if (getattr(self, owner_name, None) is not owner
                    or job is None or getattr(self, name, None) != job):
                return
            setattr(self, name, None)
            setattr(self, owner_name, None)
            callback()

        try:
            job = (self.app.after_idle(run) if delay is None
                   else self.app.after(delay, run))
        except tk.TclError:
            return False
        setattr(self, name, job)
        setattr(self, owner_name, owner)
        if old is not None and old != job:
            try:
                self.app.after_cancel(old)
            except tk.TclError:
                pass
        return True

    def request_visible(self) -> None:
        """Coalesce scrolling; only cheap stat/Tk operations on main thread."""
        if not self._visible_enabled() or self._refresh_job is not None:
            return
        self._register_timer("_refresh_job", self._render_visible)

    def _trim_photo_cache(self) -> None:
        """Keep attached images alive; bound the remainder by the cache limit."""
        if len(self._photos) <= PHOTO_CACHE_LIMIT:
            return
        attached = set(self._attached.values())
        for key in tuple(self._photos):
            if len(self._photos) <= PHOTO_CACHE_LIMIT:
                break
            if key not in attached:
                del self._photos[key]

    def _render_visible(self) -> None:
        """Attach already-decoded PhotoImages; enqueue misses without blocking."""
        self._refresh_job = None
        project = getattr(self.app, "project", None)
        if project is None or not self._visible_enabled():
            return
        try:
            rows = [str(iid) for iid in self.app._visible_page_list_iids()]
            if not rows and self.tree.get_children("") and self._empty_view_retries < 12:
                self._empty_view_retries += 1
                self._register_timer("_refresh_job", self._render_visible, 100)
                return
            self._empty_view_retries = 0
            self._update_visible_order(rows)
            visible = set(rows)
            for iid in set(self._attached) - visible:
                if self.tree.exists(iid):
                    self.tree.item(iid, image="")
                self._attached.pop(iid, None)
            for iid in rows:
                try:
                    index = int(iid)
                except (ValueError, TypeError):
                    continue
                key = self._view_key(index)
                if key is None:
                    if self.tree.exists(iid):
                        self.tree.item(iid, image="", text="×")
                    self._attached.pop(iid, None)
                    continue
                if self._attached.get(iid) == key:
                    continue
                photo = self._photos.get(key)
                if photo is not None and self.tree.exists(iid):
                    self._photos.move_to_end(key)
                    self.tree.item(iid, image=photo, text="")
                    self._attached[iid] = key
                else:
                    if self.tree.exists(iid):
                        self.tree.item(iid, image="", text=("×" if self._worker_failures.get(index) == key else "…"))
                    self._attached.pop(iid, None)
            self._trim_photo_cache()
            self._dispatch_jobs()
        except tk.TclError:
            return

    def _update_visible_order(self, rows: list[str]) -> None:
        # Native row order belongs to the page index: scrolling only changes
        # viewport priority, not the background order. Other tree adapters
        # may reorder without notifying us; retain their conservative path.
        managed = (type(self.tree) is ttk.Treeview
                   and getattr(self.app, "_page_thumbnails", None) is self
                   and getattr(self.app, "page_list", None) is self.tree)
        if rows != self._visible_order and not managed:
            self._warm_priority_key = None
        self._visible_order = rows

    def rows_reordered(self) -> None:
        """Invalidate background priorities only after an actual row reorder."""
        self._warm_priority_key = None

    def _warm_priority(self, project: Any) -> tuple:
        try:
            current = int(getattr(self.app, "current_index", 0))
        except (TypeError, ValueError):
            current = 0
        if not 0 <= current < len(project.images):
            current = 0
        return (
            current, getattr(self.app, "_page_list_sort_column", None),
            bool(getattr(self.app, "_page_list_sort_descending", False)),
            len(project.images),
        )

    def _rebuild_warm_order(self, project: Any) -> None:
        priority = self._warm_priority(project)
        if priority == self._warm_priority_key:
            return
        try:
            displayed = self.tree.get_children("")
        except (AttributeError, tk.TclError):
            displayed = tuple(str(i) for i in range(len(project.images)))
        self._warm_order = _pending_priority_indices(
            len(project.images), priority[0], displayed, self._warm_done,
        )
        self._warm_cursor = 0
        self._warm_priority_key = priority

    def _schedule_warm_cache(self) -> None:
        """Keep cache-wide precomputation running in background, not Tk."""
        if self._visible_enabled():
            self._dispatch_jobs()

    def _candidate_indices(self, project: Any) -> Iterator[int]:
        """Yield viewport priorities, then unfinished work without copying the queue."""
        visible = list(self._visible_order)
        current_index = self._warm_priority(project)[0]
        current = str(current_index)
        if current in visible:
            pivot = visible.index(current)
            visible = visible[pivot:] + visible[:pivot]
        top = []
        for iid in visible:
            try:
                index = int(iid)
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(project.images) and index not in top:
                top.append(index)
        if current_index not in top and current_index not in self._warm_done:
            top.insert(0, current_index)
        # Visible pages are always reconsidered, including completed pages
        # whose source identity may have changed. Background-only completed
        # pages do not need to be stat'ed again on each two-worker dispatch.
        yield from top
        # Only enumerate the full Treeview after viewport priorities are
        # exhausted. Scrolling usually fills both worker slots before that.
        # _warm_done contains only indices of the current project; after all
        # pages have warmed there is no background order left to rebuild.
        if len(self._warm_done) == len(project.images):
            return
        self._rebuild_warm_order(project)
        seen = set(top)
        order = self._warm_order
        while self._warm_cursor < len(order) and order[self._warm_cursor] in self._warm_done:
            self._warm_cursor += 1
        for offset in range(self._warm_cursor, len(order)):
            index = order[offset]
            if index not in seen and index not in self._warm_done:
                yield index

    def _foreground_page_work_pending(self) -> bool:
        """Let the first actionable Main/Review render own new decode capacity."""
        if getattr(self.app, "_project_switch_committing", False):
            return True
        active = getattr(self.app, "_ui_worker_key_active", None)
        if not callable(active):
            return False
        if active("project-load") or active("page-load"):
            return True
        review = getattr(self.app, "review_window", None)
        return review_foreground_crop_pending(review, active)

    def _dispatch_jobs(self) -> None:
        project = getattr(self.app, "project", None)
        if project is None or not self._visible_enabled():
            return
        if self._foreground_page_work_pending():
            # Existing worker results still drain and visible cache hits
            # still attach. Defer only new optional decodes, then revisit
            # the real viewport through the normal coalesced refresh.
            if self._refresh_job is None:
                # Initial project publication also settles the native
                # workspace fit. Give that first drawable viewport a
                # slightly longer quiet interval than ordinary navigation.
                delay = 120 if getattr(self.app, "_project_switch_committing", False) else 48
                self._register_timer("_refresh_job", self._render_visible, delay)
            self._schedule_poll()
            return
        project_id = self._current_project_id()
        if project_id != self._warm_project_key:
            self._warm_project_key = project_id
            self._warm_priority_key = None
            self._warm_done = set()
        if self._tasks.active >= 2:
            self._schedule_poll()
            return
        names = self._cache_names_for_project()
        candidates = iter(self._candidate_indices(project))
        submitted_visible = False
        # Reserve a complete viewport pass, plus bounded background probes.
        # Missing/unreadable scans never occupy a worker slot, so capacity
        # alone would otherwise allow a single Tk callback to stat thousands.
        budget = len(self._visible_order) + 1 + _WARM_PROBE_BUDGET
        probes = 0
        exhausted = False
        # Check capacity before advancing the generator: its next candidate
        # may require enumerating and rebuilding the entire warm queue.
        while self._tasks.active < 2 and probes < budget:
            try:
                index = next(candidates)
            except StopIteration:
                exhausted = True
                break
            probes += 1
            # Pending terminals revalidate their source before publication.
            # No second filesystem probe is needed merely to skip the ticket.
            if index in self._worker_pending:
                continue
            key = self._view_key(index)
            if key is None:
                self._warm_done.add(index)
                continue
            iid = str(index)
            if self._attached.get(iid) == key and index in self._warm_done:
                continue
            if self._worker_failures.get(index) == key:
                continue
            if index in self._warm_done and iid not in self._visible_order:
                continue
            # Reuse Tk photo if a scrolled-out page becomes visible again.
            photo = self._photos.get(key)
            if photo is not None and iid in self._visible_order:
                self._photos.move_to_end(key)
                if self.tree.exists(iid):
                    self.tree.item(iid, image=photo, text="")
                    self._attached[iid] = key
                continue
            token = (self._generation, key)
            ticket = self._tasks.submit(
                index, token, Path(project.root),
                Path(project.images[index]), names,
            )
            if ticket is None:
                # A refusing task owner cannot acquire another candidate.
                # Let a live terminal or a later explicit refresh retry.
                exhausted = True
                break
            self._worker_pending[index] = (ticket, token)
            submitted_visible |= iid in self._visible_order
        if (not exhausted and probes >= budget and self._tasks.active < 2
                and len(self._warm_done) < len(project.images)
                and self._refresh_job is None):
            self._register_timer("_refresh_job", self._render_visible, 12)
        self._schedule_poll(first_visible=submitted_visible)

    def _schedule_poll(self, *, first_visible: bool = False) -> None:
        if not self._tasks.active:
            return
        visible_pending = any(
            str(index) in self._visible_order for index in self._worker_pending
        )
        if self._poll_job is not None:
            if not visible_pending or not self._poll_background:
                return
            # Scrolling can make in-flight background work visible. Keep
            # the accepted slow observer until a faster one is registered.
            first_visible = True

        # Warm hits often finish before the first regular poll. Probe once
        # soon after a visible submission; a slow worker falls back to 20 ms.
        # Background work retains its original cadence and no worker calls Tk.
        delay = (4 if first_visible else 20) if visible_pending else 50
        if self._register_timer("_poll_job", self._collect_results, delay):
            self._poll_background = not visible_pending

    def _collect_results(self) -> None:
        """Only Tk event loop touches Treeview and ImageTk.PhotoImage."""
        self._poll_job = None
        results = self._tasks.collect()
        try:
            for result in results:
                pending = self._worker_pending.get(result.page_index)
                # A completion must own the currently registered ticket, not
                # merely match the source and generation. A duplicate or retired
                # result cannot publish pixels or mark a newer job as failed.
                if pending is None or pending[0] != result.ticket:
                    continue
                del self._worker_pending[result.page_index]
                if pending[1] != result.identity:
                    continue
                generation, key = result.identity
                if (result.cancelled or generation != self._generation or
                    not self._visible_enabled() or
                    self._view_key(result.page_index) != key):
                    continue
                if result.error is not None or result.image is None:
                    # Failed scans remain failed until source identity changes,
                    # resize/reopen, or the user explicitly re-enables thumbnails.
                    self._worker_failures[result.page_index] = key
                    self._warm_done.add(result.page_index)
                    iid = str(result.page_index)
                    try:
                        if iid in self._visible_order and self.tree.exists(iid):
                            self.tree.item(iid, image="", text="×")
                    except tk.TclError:
                        pass  # A vanished row must not discard other completions.
                    continue
                self._warm_done.add(result.page_index)
                iid = str(result.page_index)
                try:
                    if iid not in self._visible_order or not self.tree.exists(iid):
                        continue
                    photo = _thumbnail_photo(result, self.width, self.tree)
                    # Publish before caching: a rejected row update is not a cache hit.
                    self.tree.item(iid, image=photo, text="")
                    self._photos[key] = photo
                    self._photos.move_to_end(key)
                    self._attached[iid] = key
                    self._trim_photo_cache()
                except (OSError, ValueError, tk.TclError):
                    # Do not decode the same source repeatedly if publication
                    # fails. A changed identity or explicit refresh can retry.
                    self._worker_failures[result.page_index] = key
                    try:
                        if self.tree.exists(iid):
                            self.tree.item(iid, image="", text="×")
                        self._attached.pop(iid, None)
                    except tk.TclError:
                        pass
                    continue
        finally:
            # Native worker images are private, including stale/offscreen
            # completions and failures. Tk retains its independently uploaded
            # pixels. Alternate result producers keep their borrowed images.
            for result in results:
                release_collected_thumbnail(result)
        if self._visible_enabled():
            self._dispatch_jobs()
        elif getattr(self._tasks, "active", 0):
            # A worker may finish after an earlier empty poll. Continue only
            # the bounded drain; disabled views cannot enqueue new decodes.
            self._schedule_poll()

    def project_rows_ready(self) -> None:
        self._empty_view_retries = 0
        self._warm_priority_key = None
        self._visible_order = []
        self.request_visible()
        self._schedule_warm_cache()


__all__ = [
    "PageThumbnailController", "prioritized_page_indices", "visible_page_iids",
    "normalized_thumbnail_width", "preview_bounds",
    "DEFAULT_THUMBNAIL_WIDTH", "MIN_THUMBNAIL_WIDTH",
    "MAX_THUMBNAIL_WIDTH", "THUMBNAIL_STEP",
]
