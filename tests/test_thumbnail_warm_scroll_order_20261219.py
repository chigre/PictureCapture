"""Managed native scroll does not invalidate background order; sorting does."""
from types import SimpleNamespace as NS
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.ui import page_thumbnails as thumbs
from picture_capture.ui import page_index_workflow as index


def controller(tree):
    view=thumbs.PageThumbnailController.__new__(thumbs.PageThumbnailController)
    view.tree=tree
    view.app=NS(page_list=tree,_page_thumbnails=view,current_index=2,
                _page_list_sort_column="page",_page_list_sort_descending=False)
    view._visible_order=["0"]
    view._warm_priority_key=("prior",)
    return view


def test_adapter_viewport_keeps_conservative_invalidation():
    view=controller(NS())
    view._update_visible_order(["1"])
    assert view._warm_priority_key is None


@pytest.mark.parametrize("managed",[True,False])
def test_real_tree_viewport_and_sort_priorities(managed):
    try:
        root=tk.Tk()
    except tk.TclError:
        pytest.skip("requires Tk display")
    try:
        root.withdraw()
        tree=ttk.Treeview(root,columns=("page",))
        for i in range(8):
            tree.insert("","end",iid=str(i),values=(str(i),))
        view=controller(tree)
        if not managed:
            view.app._page_thumbnails=None
        project=NS(images=list(range(8)))
        view._warm_done={0,1,2}
        view._warm_order=[]
        view._warm_cursor=0
        view._rebuild_warm_order(project)
        initial=view._warm_order
        key=view._warm_priority_key
        view._update_visible_order(["5","6"])
        assert view._warm_priority_key==(key if managed else None)
        view._rebuild_warm_order(project)
        assert (view._warm_order is initial)==managed
        assert view._warm_order==[3,4,5,6,7]
        # Sorting with the same sort column/direction can still reorder rows
        # when metadata values change. Invalidate on the real order mutation.
        tree.set_children("",*reversed(tree.get_children("")))
        view.rows_reordered()
        view._rebuild_warm_order(project)
        assert view._warm_order==[7,6,5,4,3]
    finally:
        root.destroy()


@pytest.mark.parametrize("changed",[True,False])
def test_sort_notifies_thumbnails_only_when_order_changes(changed):
    calls=[]
    rows={"0":("a",),"1":("b",)}
    tree=NS(get_children=lambda *_:("0","1"),item=lambda iid,*_:rows[iid],
            set_children=lambda *args:calls.append(("set",args)))
    view=NS(page_list=tree,_page_list_sort_column="page",_page_list_sort_descending=changed,
            _page_thumbnails=NS(rows_reordered=lambda:calls.append(("invalidate",))),
            _update_page_list_sort_headings=lambda:None,
            _schedule_page_cell_overlay_refresh=lambda:None)
    index._apply_page_list_sort(view,NS(_sorted_page_list_rows=lambda rows,*_:list(reversed(rows)) if changed else rows))
    assert calls==([("set",("","1","0")),("invalidate",)] if changed else [])
