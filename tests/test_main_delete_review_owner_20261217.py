"""The ordinary Review window owns deletion while both views edit the same page."""
from pathlib import Path
from types import SimpleNamespace as NS
import tkinter as tk

import pytest

from picture_capture.models import Entry
from picture_capture.ui.main_entry_actions import delete_entry


def _scene():
    first, second = Entry("one", 80, 76), Entry("two", 85, 156)
    calls = []
    page = Path("page.png")
    app = NS(current_page=page, project=object(), entries=[first, second], entry_editor_bindings=[],
             status_var=NS(set=lambda msg: calls.append(("status", msg))))
    review = NS(parent=app, winfo_exists=lambda: True, _rendered_page_stem=page.stem,
                row_entries=[second, first], vars=[NS(get=lambda: "two"), NS(get=lambda: "ONE")],
                simplified_vars=[NS(get=lambda: "√"), NS(get=lambda: "√")],
                simplified_actual_values=["two", "one"], simplified_manual_flags=[False, False],
                _review_render_original_words={id(first): "one", id(second): "two"},
                _simplified_dirty_pages=set(),
                _simplified_display_from_value=lambda word, val, manual:
                "√" if not manual and word == val else val,
                delete_review_entry=lambda index: calls.append(("delete", index)))
    review._bound_row_entries = lambda: review.row_entries
    app.review_window = review

    def bypass():
        raise AssertionError("raw main editor sync may not bypass Review ownership")

    app._claim_page_for_manual_edit = app._sync_entry_editor_texts = bypass
    return app, review, second, NS(tk=tk), calls


def test_main_delete_routes_exact_bound_index_and_leaves_survivor_draft_to_owner():
    app, review, target, deps, calls = _scene()
    assert delete_entry(app, deps, target) == "break"
    assert calls == [("delete", 0)]
    assert review.vars[1].get() == "ONE"


@pytest.mark.parametrize("source", ["review", "main", "simplified", "staged_simplified"])
def test_main_delete_never_discards_unsaved_target(source):
    app, review, target, deps, calls = _scene()
    if source == "review":
        review.vars[0].get = lambda: "TWO"
    elif source == "main":
        app.entry_editor_bindings = [(NS(get=lambda: "TWO"), target)]
    elif source == "simplified":
        review.simplified_vars[0].get = lambda: "手动简体"
    else:
        stem = app.current_page.stem
        deps.simplified_entry_key = lambda x, y: f"{x},{y}"
        deps.simplified_review_path_for_image = lambda page: page.with_suffix(".json")
        deps.read_simplified_records = lambda _: {}
        review._simplified_dirty_pages.add(stem)
        review._simplified_page_cache = {stem: {"85,156": {"text": "手动简体", "manual": True}}}
    assert delete_entry(app, deps, target) == "break"
    assert calls[0][0] == "status" and "未保存" in calls[0][1]
    assert app.entries[-1] is target and review.row_entries[0] is target


def test_current_review_with_stale_binding_cannot_fall_back_to_raw_delete():
    app, review, target, deps, calls = _scene()
    review.row_entries[0] = Entry("two", 85, 156)
    assert delete_entry(app, deps, target) == "break"
    assert calls[0][0] == "status" and "未删除" in calls[0][1]
    assert app.entries[-1] is target
    calls.clear()
    assert delete_entry(app, deps, review.row_entries[0]) == "break"
    assert not calls


def test_partial_simplified_metadata_does_not_drop_a_live_row():
    app, review, target, deps, calls = _scene()
    review.simplified_actual_values.clear()
    assert delete_entry(app, deps, target) == "break"
    assert calls[0][0] == "status" and "未删除" in calls[0][1]
    assert app.entries[-1] is target and review.row_entries[0] is target
