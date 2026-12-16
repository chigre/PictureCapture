"""An obsolete canvas preview must not become a new manual model edit."""
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk

import pytest

from picture_capture.proofreading import main_editor_sync as sync
from picture_capture.ui.main_entry_actions import update_entry


@pytest.fixture
def case():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    row = SimpleNamespace(word="原词", x=10, y=20, confidence=0.9,
                          candidate_id=None, manually_selected=False)
    widget = tk.Entry(root)
    widget.insert(0, row.word)
    page = Path("001.png")
    app = SimpleNamespace(current_page=page, entries=[row], project=object(),
                          entry_editor_bindings=[(widget, row)], status_var=tk.StringVar(root),
                          _claim_page_for_manual_edit=lambda: True,
                          _style_entry_editor=lambda *args: None)
    review = SimpleNamespace(parent=app, row_entries=[row],
                             vars=[tk.StringVar(root, value=row.word)],
                             _rendered_page_stem=page.stem, _filter_rows_active=False,
                             _review_render_original_words={id(row): row.word},
                             winfo_exists=lambda: True)
    review._bound_row_entries = lambda: list(review.row_entries)
    app.review_window = review
    sync.bind_review_word_preview(review, 0)
    try:
        yield app, review, row, widget
    finally:
        root.destroy()


def delayed_preview(app, review, row, widget, current):
    review.vars[0].set("过期预览")
    app.entry_editor_bindings = []
    review.vars[0].set(current)
    app.entry_editor_bindings = [(widget, row)]
    assert widget.get() == "过期预览"


@pytest.mark.parametrize("current", ["原词", "最新校对"])
def test_bridge_repairs_delayed_preview_even_without_staged_edits(case, current):
    app, review, row, widget = case
    delayed_preview(app, review, row, widget, current)
    assert sync.bridge_main_canvas_text_into_review(review) == 0
    assert widget.get() == review.vars[0].get() == current
    assert row.word == "原词"
    assert row.confidence == 0.9


@pytest.mark.parametrize("current", ["原词", "最新校对"])
def test_focusout_cannot_commit_ignored_preview_to_model(case, current):
    app, review, row, widget = case
    delayed_preview(app, review, row, widget, current)
    update_entry(app, SimpleNamespace(tk=tk), row, widget)
    assert row.word == "原词"
    assert row.confidence == 0.9 and not row.manually_selected
    assert widget.get() == review.vars[0].get() == current


def test_focusout_still_stages_actual_main_edit(case):
    app, review, row, widget = case
    widget.delete(0, "end")
    widget.insert(0, "人工输入")
    update_entry(app, SimpleNamespace(tk=tk), row, widget)
    assert review.vars[0].get() == "人工输入"
    assert row.word == "原词"
    assert row.confidence == 0.9


def test_focusout_preserves_real_conflict(case):
    app, review, row, widget = case
    review.vars[0].set("校对输入")
    widget.delete(0, "end")
    widget.insert(0, "独立主界面输入")
    update_entry(app, SimpleNamespace(tk=tk), row, widget)
    assert row.word == "原词"
    assert widget.get() == "独立主界面输入"
    assert review.vars[0].get() == "校对输入"
    assert "冲突" in app.status_var.get()


def test_main_editor_can_commit_when_review_is_closed(case):
    app, review, row, widget = case
    app.review_window = None
    widget.delete(0, "end")
    widget.insert(0, "人工输入")
    update_entry(app, SimpleNamespace(tk=tk), row, widget)
    assert row.word == "人工输入"
    assert row.confidence is None and row.manually_selected
