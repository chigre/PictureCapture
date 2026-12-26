"""Managed native scrolling does not rebuild the entire warm queue."""
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui import page_thumbnails as ui
from picture_capture.ui import page_index_workflow as inventory


class Tree:
    def __init__(self, count):
        self.order=tuple(map(str,range(count)))
        self.reads=0
    def get_children(self,parent=""):
        self.reads+=1
        return self.order
    def set_children(self,parent,*order):
        self.order=order


def make_preview(tree,count):
    p=ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    project=NS(images=range(count))
    p.tree=tree
    p.app=NS(project=project,page_list=tree,_page_thumbnails=p,current_index=3,
             _page_list_sort_column="page",_page_list_sort_descending=False)
    p._warm_done=set(range(count//2))
    p._warm_priority_key=None
    p._warm_order=[]
    p._warm_cursor=0
    p._visible_order=[]
    return p,project


def test_managed_scroll_keeps_queue_until_real_reorder(monkeypatch):
    monkeypatch.setattr(ui,"ttk",NS(Treeview=Tree))
    tree=Tree(10000)
    p,project=make_preview(tree,10000)
    p._rebuild_warm_order(project)
    initial=p._warm_order
    p._warm_cursor=11
    for start in range(100,1000,30):
        rows=[str(i) for i in range(start,start+5)]
        p._update_visible_order(rows)
        p._rebuild_warm_order(project)
        assert p._warm_order is initial and p._warm_cursor==11
        assert next(p._candidate_indices(project))==start
    assert tree.reads==1
    tree.order=tuple(reversed(tree.order))
    p.rows_reordered()
    p._rebuild_warm_order(project)
    assert tree.reads==2 and p._warm_cursor==0
    assert p._warm_order==[i for i in ui.prioritized_page_indices(
        len(project.images),3,tree.order) if i not in p._warm_done]
    p.app.current_index=9999
    p._rebuild_warm_order(project)
    assert tree.reads==3 and p._warm_order[0]==9999


@pytest.mark.parametrize("alternate", ["type","unregistered","other_tree"])
def test_alternate_view_keeps_conservative_invalidation(monkeypatch,alternate):
    monkeypatch.setattr(ui,"ttk",NS(Treeview=Tree))
    tree=Tree(20) if alternate!="type" else type("Adapter",(Tree,),{})(20)
    p,project=make_preview(tree,20)
    if alternate=="unregistered":
        p.app._page_thumbnails=None
    elif alternate=="other_tree":
        p.app.page_list=Tree(20)
    p._rebuild_warm_order(project)
    p._update_visible_order(["4"])
    p._rebuild_warm_order(project)
    assert tree.reads==2


@pytest.mark.parametrize("changed",[False,True])
def test_inventory_notifies_only_after_changed_sort(monkeypatch,changed):
    tree=Tree(4)
    calls=[]
    app=NS(page_list=tree,_page_list_sort_column="page",
           _page_list_sort_descending=changed,
           _page_thumbnails=NS(tree=tree,rows_reordered=lambda:calls.append(tree.order)),
           _update_page_list_sort_headings=lambda:None,
           _schedule_page_cell_overlay_refresh=lambda:None)
    monkeypatch.setattr(inventory,"_snapshot_page_list_rows",
                        lambda tree,deps:[(iid,(iid,)) for iid in tree.order])
    deps=NS(_sorted_page_list_rows=lambda rows,column,descending:
            list(reversed(rows)) if descending else rows)
    inventory._apply_page_list_sort(app,deps)
    assert calls==([("3","2","1","0")] if changed else [])
