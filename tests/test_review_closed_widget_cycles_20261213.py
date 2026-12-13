"""Closing Review releases Python child/master cycles, not shared UI state."""
import gc
import tkinter as tk
import weakref

import pytest

from picture_capture.ui.review_trace_lifecycle import dispose_closed_review_resources


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("row_widgets", [False, True])
def test_closed_review_drops_private_widget_cycles(nested, row_widgets):
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    enabled = gc.isenabled()
    gc.disable()
    try:
        outside = tk.Frame(root)
        shared = tk.StringVar(root, value="shared")
        review = tk.Toplevel(root)
        review.withdraw()
        review.parent = root
        review.focused_page_range_var = shared
        review.shared_widget = outside
        review.frame = tk.Frame(review)
        if nested:
            review.label = tk.Label(review.frame, text="text")
        if row_widgets:
            review.editors = [tk.Entry(review.frame)]
            review.editor_frames = [tk.Frame(review.frame)]
            review.simplified_editors = [tk.Entry(review.frame)]
            review.simplified_search_buttons = [tk.Button(review.frame)]
            review.ocr_result_buttons = [(tk.Button(review.frame), "ocr")]
            review.filter_editors = [tk.Entry(review.frame)]
        review.vars = [tk.StringVar(review, value="local")]
        review.thumbnails = []
        review.filter_thumbnails = []
        ref = weakref.ref(review)
        review.destroy()
        dispose_closed_review_resources(review)
        assert review.parent is root
        assert review.shared_widget is outside and outside.winfo_exists()
        assert review.focused_page_range_var is shared and shared.get() == "shared"
        del review
        assert ref() is None, "destroyed child/master cycle still retains review"
    finally:
        if enabled:
            gc.enable()
        root.destroy()
