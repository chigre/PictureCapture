"""Center against the current root-row order, including idle-time sorting."""
import tkinter as tk
from types import SimpleNamespace

import pytest

from picture_capture.ui import page_index_workflow as owner


class Tree:
    def __init__(self, rows, *, native, idle=None):
        self.rows = list(rows)
        self.idle = idle
        self.moves = []
        self.native = native
        if native:
            self.interpreter = tk.Tcl()
            self.tk = self.interpreter.tk
            self.tk.createcommand(str(self), self.command)

    def __str__(self):
        return ".page_index"

    def command(self, action, parent):
        assert (action, parent) == ("children", "")
        return tuple(self.rows)

    def get_children(self, parent):
        assert parent == ""
        assert not self.native, "native query must not copy the children to Python"
        return tuple(self.rows)

    def update_idletasks(self):
        if self.idle is not None:
            self.idle(self.rows)

    def yview(self):
        return (0.0, 0.2)

    def yview_moveto(self, value):
        self.moves.append(value)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("fault", ["none", "reorder", "delete", "missing"])
def test_center_uses_live_root_rows_after_idle(native, fault):
    rows = [str(i) for i in range(10)]
    if fault == "reorder":
        idle = lambda values: values.reverse()
    elif fault == "delete":
        idle = lambda values: values.remove("2")
    else:
        idle = None
    tree = Tree(rows, native=native, idle=idle)
    events = []
    view = SimpleNamespace(page_list=tree, _schedule_page_cell_overlay_refresh=lambda: events.append(True))
    owner._center_page_list_iid(view, SimpleNamespace(tk=tk), "missing" if fault == "missing" else "2")
    if fault in {"missing", "delete"}:
        assert tree.moves == [] and events == []
    else:
        expected = 0.65 if fault == "reorder" else 0.15
        assert tree.moves == pytest.approx([expected]) and events == [True]


def test_native_query_treats_tcl_metacharacters_as_literal_iid():
    iid = "[error injected]; * {}"
    tree = Tree(["a", "b", iid, "d", "e"], native=True)
    view = SimpleNamespace(page_list=tree, _schedule_page_cell_overlay_refresh=lambda: None)
    owner._center_page_list_iid(view, SimpleNamespace(tk=tk), iid)
    assert tree.moves == pytest.approx([0.4])
