"""Bind a modeless proofreading window to the committed main page.

The shared parent load_page() is the sole page-commit entry point, regardless
of whether navigation originated in the page list, quick buttons or review.
The old review entries must be saved *before* the parent changes current_page.
"""
from __future__ import annotations

import tkinter as tk
from typing import Any

from ..proofreading.save_notices import manual_selection_pending


def focused_review_save_pending(review: Any) -> bool:
    """Whether focused proofreading still owns unconfirmed changes."""
    return bool(
        getattr(review, "_filter_rows_active", False)
        and (
            getattr(review, "_filter_save_running", False)
            or getattr(review, "_filter_pending_changes", None)
            or getattr(review, "_filter_save_uncertain_pages", None)
            or getattr(review, "_filter_save_launch_failed", False)
        )
    )


def _live_review(app: Any) -> Any | None:
    review = getattr(app, "review_window", None)
    if review is None:
        return None
    try:
        if review.winfo_exists():
            return review
    except (AttributeError, tk.TclError, RuntimeError) as exc:
        # An unreadable window is not evidence that its human text is gone.
        raise RuntimeError("校对窗口状态暂不可确认") from exc
    app.review_window = None
    return None


def save_review_before_page_change(app: Any, index: int, *, already_saved: bool = False) -> bool | None:
    """Persist old-page edits, avoiding stale row-to-new-page misalignment.

    Return True if the review committed, False if no review save was needed,
    and None when ReviewWindow explicitly refused to save. A refused save
    MUST NOT allow navigation or stale main-canvas editor synchronization.
    """
    try:
        review = _live_review(app)
    except RuntimeError:
        app.status_var.set("校对窗口状态未确认；文字仍保留，请重试切页。")
        return None
    page = getattr(app, "current_page", None)
    if review is None or page is None:
        return False
    if already_saved:
        # A caller's skip flag is not proof that a focused writer or queued
        # manual selection has actually completed. Do not launch a write
        # here: the page may be read-only under a background batch.
        if focused_review_save_pending(review) or manual_selection_pending(app):
            return None
        return False
    if getattr(review, "_filter_rows_active", False):
        if (
            getattr(review, "_filter_save_uncertain_pages", None)
            or getattr(review, "_filter_save_launch_failed", False)
        ):
            app.status_var.set("筛选校对保存状态未确认；请核对 PDIC 后显式重试，再切换页面。")
            return None
        # Filtered rows span multiple pages, so a rendered-page-stem check
        # cannot prove that their background save has finished. Explicitly
        # fence a pending/running filtered save before changing main pages.
        if review.save(redraw_main=False) is False:
            return None
        # Keep the existing main canvas save/sync responsibility when no
        # filtered work is outstanding; do not pretend to own single-page
        # rendered rows from a cross-page filter.
        return False
    if getattr(review, "_rendered_page_stem", None) != page.stem:
        return False
    if review.save(redraw_main=False) is False:
        return None
    return True


def refresh_review_after_page_change(app: Any, preloaded: dict | None = None) -> None:
    """Show only the newly committed page, resetting focus, scroll and caches."""
    try:
        review = _live_review(app)
    except RuntimeError:
        app.status_var.set("校对窗口状态暂不可确认；请重试刷新校对界面。")
        return
    if review is None or getattr(app, "current_page", None) is None:
        return
    if getattr(review, "_filter_rows_active", False):
        # Refresh is not an explicit retry or permission to destroy edits.
        if focused_review_save_pending(review):
            app.status_var.set("筛选校对仍有未确认修改；保留校对编辑框，请完成保存后刷新。")
            return
        review._flush_focused_changes_now()
        if focused_review_save_pending(review):
            app.status_var.set("筛选校对仍有未确认修改；保留校对编辑框，请完成保存后刷新。")
            return
    review.active_index = 0
    review._active_crop_fixed_size = None
    review._active_crop_page_stem = None
    review._review_display_crops = []
    review._clear_review_workspace("正在加载当前页词条切片…")
    review._sync_review_height_vars()
    if getattr(review, "_filter_rows_active", False):
        # The selected page takes priority over cross-page focused filtering.
        review.review_mode_var.set("single")
        review._change_review_mode()
    else:
        review._set_filter_navigation(False)
        # The proofreading pager's already-prefetched PIL crops remain valid
        # only when the effective crop/profile signature still matches.
        crops = None
        if (
            not review.review_zoom_auto and preloaded is not None
            and preloaded.get("review_key") == review._review_prefetch_key()
        ):
            crops = preloaded.get("review_crops")
        if crops is not None and len(crops) == len(app.entries):
            review.render_rows(preloaded_crops=list(crops))
        else:
            review._request_render_rows(focus_index=0, reset_scroll=True)
    review._reset_rows_scroll_top()
    review._update_title()
