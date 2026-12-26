"""Exercise native Tcl row batching with adversarial literal cell values."""
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.ui.page_index_seed import clear_page_rows, insert_page_rows, reconcile_native_page_rows


def test_native_batch_and_failure_in_fresh_process():
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--native-seed"],
                            capture_output=True, text=True, timeout=30)
    if result.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(result.stderr.strip())
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise_native():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and ("no display name" in str(exc).lower()
                or "couldn't connect to display" in str(exc).lower()):
            print(exc, file=sys.stderr)
            return 77
        raise
    root.withdraw()
    try:
        old = ttk.Treeview(root, columns=tuple("abcdef"))
        new = ttk.Treeview(root, columns=tuple("abcdef"))
        for count in (0, 1, 511, 512, 513, 3000):
            for tree in (old, new):
                children = tree.get_children()
                if children:
                    tree.delete(*children)
            rows = [(str(i), ("●", f"頁 {i} {{}} [set unexpected 1]; $x \\ 啁𠯩\n", "", "", "一致", ""))
                    for i in range(count)]
            for iid, values in rows:
                old.insert("", "end", iid=iid, values=values)
            insert_page_rows(new, rows)
            assert new.get_children() == old.get_children()
            for iid, _ in rows:
                assert new.item(iid, "values") == old.item(iid, "values")
            assert not root.tk.call("info", "exists", "unexpected")
        tree = ttk.Treeview(root, columns=("page",))
        original = tree.insert
        calls = []
        def insert(*args, **kwargs):
            calls.append(kwargs["iid"])
            return original(*args, **kwargs)
        tree.insert = insert
        insert_page_rows(tree, [("0", ("字",)), ("1", ("word",))])
        assert calls == ["0", "1"]
        tree = ttk.Treeview(root, columns=("page",))
        with pytest.raises(tk.TclError):
            insert_page_rows(tree, [("0", ("first",)), ("0", ("second",)), ("1", ("third",))])
        assert tree.get_children() == ("0",)
        assert tree.item("0", "values") == ("first",)
        _exercise_restored_fill_status(root)
        _exercise_native_clear(root)
        _exercise_native_reconcile(root)
    finally:
        root.destroy()
    return 0


def _exercise_restored_fill_status(root):
    from types import SimpleNamespace
    from picture_capture.ui import project_session_workflow as owner

    main = ttk.Treeview(root, columns=tuple("abcdef"))
    mini = ttk.Treeview(root, columns=tuple("abcdef"))
    main.insert("", "end", iid="old")
    mini.insert("", "end", iid="old")
    project = SimpleNamespace(images=[Path("頁 1.png"), Path("啁𠯩.png"), Path("[set x 1].png")])
    calls = []

    def no_section(index):
        pytest.fail(f"unexpected SECTION read: {index}")

    view = SimpleNamespace(page_list=main, workspace_mini_page_list=mini,
                           _bookmark_stems=lambda: {"啁𠯩"},
                           _word_fill_status_text=lambda i: calls.append(i) or ("一致", "少 2", "待重新核对")[i],
                           _page_section_count_text=no_section)
    owner._populate_project_page_rows(view, project)
    expected = [("", "頁 1", "", "", "一致", ""), ("●", "啁𠯩", "", "", "少 2", ""),
                ("", "[set x 1]", "", "", "待重新核对", "")]
    for tree in (main, mini):
        assert tree.get_children() == ("0", "1", "2")
        assert [tree.item(i, "values") for i in tree.get_children()] == expected
    assert calls == [0, 1, 2]


def test_adapter_keeps_individual_insert_calls():
    calls = []
    class Adapter:
        def insert(self, *args, **kwargs):
            calls.append((args, kwargs))
    insert_page_rows(Adapter(), [("0", ("", "字")), ("1", ("●", "word"))])
    assert calls == [(('', 'end'), {'iid': '0', 'values': ('', '字')}),
                     (('', 'end'), {'iid': '1', 'values': ('●', 'word')})]


def _exercise_native_clear(root):
    for count in (0, 1, 513, 3000):
        old = ttk.Treeview(root)
        new = ttk.Treeview(root)
        for tree in (old, new):
            tree.insert("", "end", iid="detached")
            tree.detach("detached")
            for i in range(count):
                iid = f"頁 {i} {{}} [set unexpected 1]; $x"
                tree.insert("", "end", iid=iid)
                if i == 0:
                    tree.insert(iid, "end", iid="nested")
        children = old.get_children()
        if children:
            old.delete(*children)
        clear_page_rows(new)
        assert new.get_children() == old.get_children() == ()
        assert new.exists("detached") and old.exists("detached")
        assert not new.exists("nested") and not old.exists("nested")
        assert not root.tk.call("info", "exists", "unexpected")
        old.destroy()
        new.destroy()


@pytest.mark.parametrize("children", [(), ("0", "1")])
def test_clear_adapter_preserves_original_delete_contract(children):
    calls = []
    class Adapter:
        def get_children(self):
            calls.append("children")
            return children
        def delete(self, *args):
            calls.append(args)
    clear_page_rows(Adapter())
    assert calls == (["children", children] if children else ["children"])


def _exercise_native_reconcile(root):
    source = ttk.Treeview(root, columns=tuple("abcdef"))
    mini = ttk.Treeview(root, columns=tuple("abcdef"))
    for i in range(3000):
        values = ("●", f"頁 {i} {{}} [set unexpected 1]; $x \\ 啁𠯩\n", "", "", "一致", "")
        source.insert("", "end", iid=str(i), values=values)
        mini.insert("", "end", iid=str(i), values=values)
    mini.selection_set("7")
    assert reconcile_native_page_rows(source, mini)
    assert mini.selection() == ("7",)
    assert mini.get_children() == source.get_children()
    source.item("0", values=("", "changed", 3, "01", "", ""))
    source.delete("1")
    source.insert("", 0, iid="頁 {new} [set unexpected 1]", values=("", "特殊字符 啁𠯩"))
    source.insert("", "end", iid="invalid", values=("one",))
    source.move("5", "", 2)
    mini.insert("", "end", iid="obsolete", values=("", "obsolete"))
    assert reconcile_native_page_rows(source, mini)
    expected = tuple(iid for iid in source.get_children()
                     if len(source.item(iid, "values")) >= 2)
    assert mini.get_children() == expected
    assert all(tuple(map(str, mini.item(iid, "values"))) ==
               tuple(map(str, source.item(iid, "values"))) for iid in expected)
    assert mini.selection() == ("7",)
    assert not root.tk.call("info", "exists", "unexpected")
    original = mini.item
    mini.item = lambda *args, **kwargs: original(*args, **kwargs)
    assert not reconcile_native_page_rows(source, mini)
    source.destroy()
    mini.destroy()


def test_reconcile_rejects_adapters_without_mutating():
    assert not reconcile_native_page_rows(object(), object())


if __name__ == "__main__":
    raise SystemExit(_exercise_native())
