"""Page-index batching preserves live Tcl values, stable sort and viewport IDs."""
from types import SimpleNamespace as NS
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.project import page_list_helpers as helper
from picture_capture.ui import page_index_workflow as owner
from picture_capture.ui.page_list_grid import page_grid_segments


@pytest.fixture
def root():
    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    try:
        yield window
    finally:
        window.destroy()


def historical_rows(tree):
    return [(iid, tuple(tree.item(iid, "values"))) for iid in tree.get_children("")]


def deps():
    return NS(tk=tk, ttk=ttk, _sorted_page_list_rows=helper._sorted_page_list_rows)


@pytest.mark.parametrize("count", [0, 1, 300])
def test_native_snapshot_matches_per_item_reads(root, count):
    tree = ttk.Treeview(root, columns=("bookmark", "page", "section", "lined", "fill_status", "illustrations"))
    for i in range(count):
        tree.insert("", "end", iid=str(i), values=(
            "●" if i % 2 else "", f"页𠯩{i:04}", "0001", str(i % 3), "{a b}\n\t字", "",
        ))
    if count:
        tree.insert("", "end", iid="empty")
        tree.insert("", "end", iid="odd {𠯩}", values=("a b", "", "{x}"))
        tree.move(str(count-1), "", 0)
        tree.selection_set(str(count-1))
    expected = historical_rows(tree)
    assert owner._snapshot_page_list_rows(tree, deps()) == expected
    if count:
        assert tree.selection() == (str(count-1),)
        tree.detach("empty")
        tree.item("odd {𠯩}", values=("新𠯩",))
        assert owner._snapshot_page_list_rows(tree, deps()) == historical_rows(tree)


def test_native_snapshot_preserves_instance_item_override(root, monkeypatch):
    tree = ttk.Treeview(root, columns=("page",))
    tree.insert("", "end", iid="0", values=("old",))
    monkeypatch.setattr(tree, "item", lambda iid, option: ("custom𠯩",))
    assert owner._snapshot_page_list_rows(tree, deps()) == [("0", ("custom𠯩",))]


def test_non_native_snapshot_preserves_legacy_read_contract():
    tree = NS(get_children=lambda _: ("2", "0"),
              item=lambda iid, option: ("page"+iid, ""))
    assert owner._snapshot_page_list_rows(tree, deps()) == historical_rows(tree)


@pytest.mark.parametrize("width", [4, 5, 6])
@pytest.mark.parametrize("descending", [False, True])
def test_cached_sort_matches_native_uncached_order(monkeypatch, width, descending):
    rows = []
    for i in range(1400):
        common = ("一致", "少 2", "少 10", "未核对", "", "𠯩 3")[i % 6]
        row = ("●" if i % 4 else "", f"页{i:04}", str(i % 11),
               str(i % 770), common, str(i % 5))
        if width == 5:
            row = row[:2] + row[3:]
        elif width == 4:
            row = (row[1],) + row[3:]
        rows.append((str(i), row if i % 17 else row[:-1]))
    for column in ("page", "bookmark", "section", "lined", "fill_status", "illustrations", "unknown"):
        native = helper._natural_text_key
        with monkeypatch.context() as patch:
            patch.setattr(helper, "_natural_text_key", lambda value: native(value))
            expected = helper._sorted_page_list_rows(rows, column, descending)
        actual = helper._sorted_page_list_rows(rows, column, descending)
        assert actual == expected
        assert all(a is b for a, b in zip(actual, expected))


@pytest.mark.parametrize("spec,expected", [
    (("#all",), ("bookmark", "page", "lined")),
    (("lined", "bookmark"), ("lined", "bookmark")),
    ((2, 0), ("lined", "bookmark")),
    ((), ()),
])
def test_native_column_identity_and_grid_follow_display_columns(root, spec, expected):
    tree = ttk.Treeview(root, columns=("bookmark", "page", "lined"), show="tree headings")
    tree.configure(displaycolumns=spec)
    tree.column("#0", width=50, stretch=False)
    for name in ("bookmark", "page", "lined"):
        tree.column(name, width=100, stretch=False)
    tree.insert("", "end", iid="0", values=("●", "one", "10"))
    tree.pack(fill="both", expand=True)
    root.geometry("520x350")
    root.update()
    app = NS(page_list=tree, tk=tree.tk)
    for pos, name in enumerate(expected, 1):
        bounds = tree.bbox("0", f"#{pos}")
        assert bounds
        assert owner._page_list_column_at(app, deps(), bounds[0] + bounds[2]//2) == name
    native_expected = []
    for column in ("#0", *expected):
        bounds = tree.bbox("0", column)
        if bounds and 0 < bounds[0]+bounds[2]-1 < tree.winfo_width():
            native_expected.append(bounds[0]+bounds[2]-1)
    assert [x for x,y,w,h in page_grid_segments(tree) if w == 1] == native_expected


def test_real_sort_preserves_selection_and_compact_mirror(root):
    tree = ttk.Treeview(root, columns=("page", "lined", "fill", "illustrations"))
    mini = ttk.Treeview(root, columns=("page", "lined", "fill", "illustrations"))
    for widget in (tree, mini):
        for iid, name in (("10", "page10"), ("2", "page2"), ("0", "")):
            widget.insert("", "end", iid=iid, values=(name, "0", "", ""))
    tree.selection_set("10")
    tree.focus("10")
    calls = []
    app = NS(page_list=tree, workspace_mini_page_list=mini, _page_list_sort_column="page",
             _page_list_sort_descending=False, current_index=10,
             _update_page_list_sort_headings=lambda: calls.append("headings"),
             _schedule_page_cell_overlay_refresh=lambda: calls.append("refresh"),
             _center_page_list_iid=lambda iid: pytest.fail("background sort must not scroll"))
    owner._apply_page_list_sort(app, deps())
    assert tree.get_children() == mini.get_children() == ("2", "10", "0")
    assert tree.selection() == ("10",) and tree.focus() == "10"
    assert calls == ["headings", "refresh"]
