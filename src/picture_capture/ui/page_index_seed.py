"""Bounded Tcl batching for native page-index row creation."""
from __future__ import annotations

from tkinter import ttk

_NATIVE_INSERT = ttk.Treeview.insert
_BATCH_SIZE = 512
_INSERT_ROWS = (
    "tree rows",
    "foreach row $rows { $tree insert {} end -id [lindex $row 0] -values [lindex $row 1] }",
)


def insert_page_rows(tree, rows) -> None:
    """Insert stable iids and values without evaluating user-provided text.

    Pass rows as nested Tcl list objects, never interpolated into script source.
    Keep subclasses, injected insert methods and non-Tk adapters on the
    historical Python path. Do not retry a partially applied native batch.
    """
    if (type(tree) is ttk.Treeview
            and getattr(tree.insert, "__func__", None) is _NATIVE_INSERT):
        for start in range(0, len(rows), _BATCH_SIZE):
            tree.tk.call("apply", _INSERT_ROWS, tree._w,
                         tuple(rows[start:start + _BATCH_SIZE]))
    else:
        for iid, values in rows:
            tree.insert("", "end", iid=iid, values=values)
