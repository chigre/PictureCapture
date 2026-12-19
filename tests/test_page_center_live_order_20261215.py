"""Center against the current root-row order, including idle-time sorting."""
import tkinter as tk
from types import SimpleNamespace

import pytest

from picture_capture.ui import page_index_workflow as owner


class Tree:
    def __init__(self, rows, *, interpreter=None, idle=None):
        self.rows = list(rows)
        self.idle = idle
        self.moves = []
        self.native = interpreter is not None
        if self.native:
            self.tk = interpreter.tk
            self.tk.createcommand(str(self), self.command)

    def close(self):
        if self.native:
            self.tk.deletecommand(str(self))
            del self.tk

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


@pytest.fixture(scope="module")
def tcl_interpreter():
    # A real, headless Tcl interpreter. Never substitute a fake or skip on an
    # initialization error; native Tcl behavior is part of this contract.
    return tk.Tcl()


@pytest.fixture
def make_tree(request):
    trees = []

    def create(rows, *, native, idle=None):
        interpreter = request.getfixturevalue("tcl_interpreter") if native else None
        tree = Tree(rows, interpreter=interpreter, idle=idle)
        trees.append(tree)
        return tree

    yield create
    # The registered bound method holds the tree alive in Tcl. Unregister it
    # even on assertion failure, before the next test uses the interpreter.
    for tree in reversed(trees):
        tree.close()


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("fault", ["none", "reorder", "delete", "missing"])
def test_center_uses_live_root_rows_after_idle(native, fault, make_tree):
    rows = [str(i) for i in range(10)]
    if fault == "reorder":
        idle = lambda values: values.reverse()
    elif fault == "delete":
        idle = lambda values: values.remove("2")
    else:
        idle = None
    tree = make_tree(rows, native=native, idle=idle)
    events = []
    view = SimpleNamespace(page_list=tree, _schedule_page_cell_overlay_refresh=lambda: events.append(True))
    owner._center_page_list_iid(view, SimpleNamespace(tk=tk), "missing" if fault == "missing" else "2")
    if fault in {"missing", "delete"}:
        assert tree.moves == [] and events == []
    else:
        expected = 0.65 if fault == "reorder" else 0.15
        assert tree.moves == pytest.approx([expected]) and events == [True]


def test_native_query_treats_tcl_metacharacters_as_literal_iid(make_tree):
    iid = "[error injected]; * {}"
    tree = make_tree(["a", "b", iid, "d", "e"], native=True)
    view = SimpleNamespace(page_list=tree, _schedule_page_cell_overlay_refresh=lambda: None)
    owner._center_page_list_iid(view, SimpleNamespace(tk=tk), iid)
    assert tree.moves == pytest.approx([0.4])


def test_native_command_can_be_reused_after_explicit_cleanup(tcl_interpreter):
    tree = Tree(["a"], interpreter=tcl_interpreter)
    assert tcl_interpreter.tk.call("info", "commands", str(tree))
    tree.close()
    assert not tcl_interpreter.tk.call("info", "commands", str(tree))
    other = Tree(["b"], interpreter=tcl_interpreter)
    try:
        assert tcl_interpreter.tk.splitlist(tcl_interpreter.tk.call(str(other), "children", "")) == ("b",)
    finally:
        other.close()


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("change", ["project", "tree", "generation", "index", "page"])
def test_center_rejects_idle_time_viewport_replacement(native, change, make_tree):
    events = []
    tree = make_tree([str(i) for i in range(10)], native=native)
    view = SimpleNamespace(page_list=tree, project=object(), current_index=2,
                           current_page="old.png", _page_meta_generation=1,
                           _schedule_page_cell_overlay_refresh=lambda: events.append(True))
    def idle(_):
        if change == "project":
            view.project = object()
        elif change == "tree":
            view.page_list = Tree(["2", "3"])
        elif change == "generation":
            view._page_meta_generation += 1
        elif change == "index":
            view.current_index = 3
        else:
            view.current_page = "new.png"
    tree.idle = idle
    owner._center_page_list_iid(view, SimpleNamespace(tk=tk), "2")
    assert tree.moves == [] and events == []
    assert view.page_list.moves == []
