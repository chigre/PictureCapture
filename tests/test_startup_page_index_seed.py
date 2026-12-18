"""Exercise native Tcl row batching with adversarial literal cell values."""
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.ui.page_index_seed import insert_page_rows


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
    finally:
        root.destroy()
    return 0


def test_adapter_keeps_individual_insert_calls():
    calls = []
    class Adapter:
        def insert(self, *args, **kwargs):
            calls.append((args, kwargs))
    insert_page_rows(Adapter(), [("0", ("", "字")), ("1", ("●", "word"))])
    assert calls == [(('', 'end'), {'iid': '0', 'values': ('', '字')}),
                     (('', 'end'), {'iid': '1', 'values': ('●', 'word')})]


if __name__ == "__main__":
    raise SystemExit(_exercise_native())
