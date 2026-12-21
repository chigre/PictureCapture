"""Bounded Tcl batching for native page-index row creation."""
from __future__ import annotations

from tkinter import ttk

_NATIVE_INSERT = ttk.Treeview.insert
_NATIVE_CHILDREN = ttk.Treeview.get_children
_NATIVE_DELETE = ttk.Treeview.delete
_NATIVE_ITEM = ttk.Treeview.item
_NATIVE_SET_CHILDREN = ttk.Treeview.set_children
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


def clear_page_rows(tree) -> None:
    """Delete the current attached rows without materializing their IDs in Python.

    Keep alternate widgets and patched methods on the original path. The
    native command receives a Tcl list as one argument, not an expanded
    argument sequence; IDs are never interpolated into script source.
    """
    if (type(tree) is ttk.Treeview
            and getattr(tree.get_children, "__func__", None) is _NATIVE_CHILDREN
            and getattr(tree.delete, "__func__", None) is _NATIVE_DELETE):
        tree.tk.call("apply", ("tree",
                     "set rows [$tree children {}]; if {[llength $rows]} { $tree delete $rows }"),
                     tree._w)
    else:
        children = tree.get_children()
        if children:
            tree.delete(*children)


# Pass the widget paths as Tcl arguments. The script never evaluates the
# filenames, row IDs, or values it reads from either native Treeview.
_RECONCILE_ROWS = (
    ("source", "mini"),
    """
    set existing {}; set desired {}; set previous [$mini children {}]
    foreach iid $previous {dict set existing $iid 1}
    foreach iid [$source children {}] {
        set values [$source item $iid -values]
        if {[llength $values] < 2} {continue}
        lappend desired $iid
        if {[dict exists $existing $iid]} {
            if {[list {*}[$mini item $iid -values]] ne [list {*}$values]} {
                $mini item $iid -values $values
            }
            dict unset existing $iid
        } else {$mini insert {} end -id $iid -values $values}
    }
    set stale [dict keys $existing]
    if {[llength $stale]} {$mini delete $stale}
    if {[$mini children {}] ne $desired} {$mini children {} $desired}
    """,
)


def reconcile_native_page_rows(source, mini) -> bool:
    """Keep a native compact mirror exact without per-row Python/Tcl calls.

    Return False only when the native route is ineligible. Once a script
    starts, let its errors propagate; retrying a partial mutation through
    the adapter would hide failures. Selection and viewport remain owned
    by the caller.
    """
    if (source is mini or type(source) is not ttk.Treeview
            or type(mini) is not ttk.Treeview or source.tk is not mini.tk
            or not source.tk.wantobjects()):
        return False
    for tree, methods in (
        (source, (("get_children", _NATIVE_CHILDREN), ("item", _NATIVE_ITEM))),
        (mini, (("get_children", _NATIVE_CHILDREN), ("item", _NATIVE_ITEM),
                ("insert", _NATIVE_INSERT), ("delete", _NATIVE_DELETE),
                ("set_children", _NATIVE_SET_CHILDREN))),
    ):
        if any(getattr(getattr(tree, name), "__func__", None) is not original
               for name, original in methods):
            return False
    source.tk.call("apply", _RECONCILE_ROWS, str(source), str(mini))
    return True
