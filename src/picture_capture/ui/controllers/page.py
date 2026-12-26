from __future__ import annotations

"""Page-selection and asynchronous page-navigation orchestration.

The controller deliberately stops at ``app.load_page``.  Committing a decoded
page into the live Tk/application state remains in ``PictureCaptureApp`` for
this migration step; this module owns only navigation decisions and background
preloading.  Keeping that seam explicit lets later PRs move page-state commit
logic independently without turning ``PictureCaptureApp`` into a mixin stack.
"""

import json
from threading import Lock
from tkinter import TclError
from typing import Any

from PIL import Image

from ..appearance import themed_display_image
from ..startup_review_seed import StartupScanCapture
from ..page_load_freshness import decode_observed_page, page_load_source_stamp
from ..page_load_payload import (
    PageLoadPayload, prepare_observed_sections, prepare_page_display,
    read_observed_pdic, read_observed_ppp, read_optional_page_ocr,
)
from ...io.formats import pdic_path
from ...preprocess.analysis_image import normalize_page_rgb
from ...preprocess.page_pixels import decoder_has_normalized_gray_pixels, normalize_owned_decoder_rgb
from ...preprocess.image_metadata_status import image_dpi
from ...persistence.project_storage import ocr_cache_root, ppp_read_path_for_image


class PageController:
    """Coordinate page navigation while the Tk root remains the state owner."""

    def __init__(self, app: Any) -> None:
        self.app = app
        # At most one high-resolution decode/resize per live controller.
        # Superseded workers waiting for this slot exit without opening files.
        self._decode_lock = Lock()

    def on_page_select(self, _event: Any) -> None:
        app = self.app
        if getattr(app, "_project_switch_committing", False) or getattr(app, "_batch_finishing", False):
            return
        if (
            getattr(app, "_batch_active", False)
            and not app._batch_foreground_pages
            and not getattr(app, "_batch_allow_page_navigation", False)
        ):
            if app.current_index >= 0 and tuple(app.page_list.selection()) != (str(app.current_index),):
                # Revert a rejected click only once. The correction itself
                # emits TreeviewSelect; subsequent callbacks must be no-ops.
                app._set_page_list_selection(app.current_index, ensure_visible=False)
            app.status_var.set("当前批量任务运行中，暂不允许切换页面；可先暂停/停止。")
            return
        selection = tuple(app.page_list.selection())
        if not selection:
            return
        focused = app.page_list.focus()
        chosen = focused if focused in selection else selection[-1]
        try:
            index = int(chosen)
        except (TypeError, ValueError):
            return
        if index != app.current_index or getattr(app, "_batch_reload_required_page", None) is not None:
            self.request_page_load(index)
        else:
            app._pending_page_index = None
            app._invalidate_ui_worker("page-load")

    def request_page_load(
        self,
        index: int,
        *,
        reset_zoom: bool = False,
        current_already_saved: bool = False,
        force: bool = False,
    ) -> bool:
        """Decode/read a target page off-thread, then commit it on the Tk thread."""
        app = self.app
        if getattr(app, "_project_switch_committing", False):
            return False
        if getattr(app, "_batch_finishing", False) and not (current_already_saved and force):
            return False
        if not app.project or not (0 <= index < len(app.project.images)):
            return False
        if (app.__dict__.get("_batch_active", False)
                and not app.__dict__.get("_batch_foreground_pages", False)
                and not app.__dict__.get("_batch_allow_page_navigation", True)):
            app.status_var.set("当前批量任务运行中，暂不允许切换页面；可先暂停/停止。")
            return False
        if getattr(app, "_batch_reload_required_page", None) is not None:
            # Re-establish the uncertain page first; do not silently clear
            # the recovery fence by navigating to a different page.
            index = app.current_index
            current_already_saved = True
            force = True
        if index == app.current_index and app.image is not None and not force:
            app._pending_page_index = None
            app._invalidate_ui_worker("page-load")
            app._set_page_list_selection(index, ensure_visible=True)
            return True
        if app._pending_page_index == index and not force:
            return True
        project = app.project
        page = project.images[index]
        project_root = project.root
        view_scale = float(app.view_scale)
        appearance_mode = app.appearance_mode
        # load_page recomputes zoom or renders binary pixels on the UI side.
        # Snapshot Tk here; a later toggle still uses the live canvas fallback.
        binary_var = getattr(app, "binary_preview_var", None)
        prepare_display = not reset_zoom and not (binary_var is not None and binary_var.get())
        # Observe the live ordinary Review on Tk, never from the worker.
        # Filtered/cross-page review has a different source owner.
        review = app.__dict__.get("review_window")
        capture_review = False
        if review is not None and not force and not getattr(review, "_filter_rows_active", False):
            try:
                capture_review = bool(review.winfo_exists())
            except (AttributeError, TclError, RuntimeError):
                pass
        token = object()
        self._page_request_token = token
        app._pending_page_index = index
        app.status_var.set(f"正在后台加载 {page.name}…")

        def owns_request():
            if (self._page_request_token is not token or app.project is not project
                    or app._pending_page_index != index):
                return False
            # A project inventory may be reconciled while the worker reads it.
            # A removed index is retired work, not a background decode error.
            try:
                return index >= 0 and project.images[index] == page
            except IndexError:
                return False

        def can_prepare():
            # Only plain Python state is read by this worker. Close may leave
            # a pending index intact while waiting for an unrelated writer.
            return (not app.__dict__.get("_ui_close_requested", False)
                    and not app.__dict__.get("_ui_worker_shutdown", False)
                    and not app.__dict__.get("_project_switch_committing", False)
                    and owns_request())

        def observe_sources():
            return page_load_source_stamp(
                page, project_root, pdic_path=pdic_path,
                ppp_read_path=ppp_read_path_for_image, ocr_root=ocr_cache_root,
            )

        def worker():
            with self._decode_lock:
                if not can_prepare():
                    return None
                return decode_current_request()

        def decode_current_request():
            before = observe_sources()
            if not can_prepare():
                return None
            capture = StartupScanCapture(
                page, before, Image.open, normalize_page_rgb,
                enabled=capture_review, navigation_gray_only=True,
            )
            image = payload = None
            try:
                # Opening a compressed image may itself block on storage.
                # Recheck ownership at each header/decoder boundary.
                decoded = decode_observed_page(
                    page, before, open_image=capture.open if capture.enabled else Image.open, dpi=image_dpi,
                    normalize=lambda opened: capture.normalize(
                        opened, normalize_owned=normalize_owned_decoder_rgb, normalize_rgb=normalize_page_rgb,
                    ) if capture.enabled else normalize_owned_decoder_rgb(opened, normalize_page_rgb),
                    grayscale=lambda opened: decoder_has_normalized_gray_pixels(opened, normalize_page_rgb),
                    should_continue=can_prepare,
                )
                if decoded is None:
                    return None
                image, source_dpi, grayscale = decoded
                if not can_prepare():
                    return None
                payload = prepare_payload(image, source_dpi, before, grayscale, capture)
                return payload
            finally:
                capture.close()
                if payload is None and image is not None:
                    image.close()

        def prepare_payload(image, source_dpi, before, grayscale, capture):
            entries = read_observed_pdic(pdic_path(page), before)
            if not can_prepare():
                return None
            polygons = read_observed_ppp(ppp_read_path_for_image(page), before)
            if not can_prepare():
                return None
            sections = prepare_observed_sections(page, before, source_size=image.size)
            if not can_prepare():
                return None
            cache_path = ocr_cache_root(project_root) / f"{page.stem}.json"
            ocr_payload = read_optional_page_ocr(cache_path, json_module=json)
            display_size = (
                max(1, round(image.width * view_scale)),
                max(1, round(image.height * view_scale)),
            )
            if not can_prepare():
                return None
            display_image = review_seed = None
            transferred = False
            try:
                probe_gray_rgb = True
                if prepare_display and capture.enabled:
                    grayscale, probe_gray_rgb = capture.display_gray_proof(
                        image, display_size, Image.Resampling.LANCZOS, appearance_mode, grayscale,
                    )
                if capture.enabled and grayscale:
                    review_seed = capture.snapshot(image, grayscale)
                if not can_prepare():
                    return None
                if prepare_display:
                    display_image = prepare_page_display(
                        image, display_size, appearance_mode, theme=themed_display_image,
                        resampling=Image.Resampling.LANCZOS, grayscale=grayscale,
                        probe_gray_rgb=probe_gray_rgb,
                        gray_plane=review_seed.private_display_plane() if review_seed is not None else None,
                    )
                if not can_prepare():
                    return None
                after = observe_sources()
                if not can_prepare():
                    return None
                payload = PageLoadPayload({
                    "page_load_source_stamp": before if before == after else None,
                    "project_root": str(project_root),
                    "index": index,
                    "image": image,
                    "source_dpi": source_dpi,
                    "entries": entries,
                    "polygons": polygons,
                    "sections": sections,
                    "ocr_payload": ocr_payload,
                    "display_size": display_size,
                    "display_image": display_image,
                    "view_scale": view_scale,
                    "appearance_mode": appearance_mode,
                    "startup_review_seed": review_seed,
                })
                transferred = True
                return payload
            finally:
                if not transferred:
                    if review_seed is not None:
                        review_seed.close()
                    if display_image is not None and display_image is not image:
                        display_image.close()

        def done(payload) -> None:
            if not can_prepare():
                if isinstance(payload, PageLoadPayload):
                    payload.release_unadopted(getattr(app, "image", None))
                return
            app._pending_page_index = None
            if payload is None:
                # A cancelled decode cannot be installed as a blank page.
                app._set_page_list_selection(app.current_index, ensure_visible=True)
                return
            app.load_page(
                index,
                reset_zoom=reset_zoom,
                preloaded=payload,
                skip_current_save=current_already_saved,
            )

        def failed(exc, detail) -> None:
            if not can_prepare():
                return
            if detail:
                print(detail)
            app._pending_page_index = None
            if app.current_index >= 0:
                app._set_page_list_selection(app.current_index, ensure_visible=True)
            app.show_error(f"加载页面失败：{page.name}", exc)

        def reject_launch() -> bool:
            if owns_request():
                app._pending_page_index = None
                try:
                    if app.current_index >= 0:
                        app._set_page_list_selection(app.current_index, ensure_visible=True)
                    app.status_var.set("后台页面加载未能启动，已保留当前页；请重试。")
                except TclError:
                    # Tk may already be tearing down; pending state is cleared.
                    pass
            return False

        try:
            generation = app._start_ui_worker("page-load", worker, done, failed)
        except (OSError, RuntimeError, TclError):
            return reject_launch()
        # The runtime returns -1 during close/shutdown without launching.
        # Older adapters returning None still represent an accepted request.
        if isinstance(generation, int) and generation < 0:
            return reject_launch()
        return True

    def change_page(
        self,
        delta: int,
        *,
        preloaded: dict | None = None,
        current_already_saved: bool = False,
        async_allowed: bool = True,
    ) -> bool:
        app = self.app
        if getattr(app, "_batch_finishing", False) or getattr(app, "_project_switch_committing", False):
            return False
        if (
            getattr(app, "_batch_active", False)
            and not app._batch_foreground_pages
            and not getattr(app, "_batch_allow_page_navigation", False)
        ):
            app.status_var.set("当前批量任务运行中，暂不允许切换页面；可先暂停/停止。")
            return False
        if getattr(app, "_batch_reload_required_page", None) is not None:
            return self.request_page_load(app.current_index, current_already_saved=True, force=True)
        if not app.project:
            return False
        base_index = (
            app._pending_page_index
            if app._pending_page_index is not None
            else app.current_index
        )
        target = base_index + delta
        if not 0 <= target < len(app.project.images):
            if (
                not current_already_saved
                and app._can_save_current_during_batch_navigation()
            ):
                app._save_current_page_by_mode()
            app.status_var.set("已经到起始页" if target < 0 else "已经到最末页")
            return False
        if preloaded is None and async_allowed:
            return self.request_page_load(
                target,
                current_already_saved=current_already_saved,
            )
        changed = app.load_page(
            target,
            preloaded=preloaded,
            skip_current_save=current_already_saved,
        )
        # Older app/test adapters returned None on successful loading.
        # Only an explicit False indicates refusal to leave the dirty page.
        return changed is not False


__all__ = ["PageController"]
