"""Page inventory metadata cannot acquire a different page through an index."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui import page_index_workflow as owner


@pytest.mark.parametrize("match", [False, True])
def test_live_counts_require_current_path_and_index(tmp_path, match):
    page = tmp_path / "page.png"
    other = tmp_path / "other.png"
    app = NS(project=NS(images=[page]), current_index=0,
             current_page=page if match else other,
             entries=[object()]*5, polygons=[object()]*6,
             _ppp_read_path=lambda p:p)
    reads=[]
    deps=NS(pdic_path=lambda p:p,
            read_pdic=lambda p:reads.append(("pdic",p)) or [object()]*2,
            read_ppp=lambda p:reads.append(("ppp",p)) or [object()]*3)
    assert owner._page_metadata(app,deps,0)==("5" if match else "2")
    assert owner._page_illustration_count_text(app,deps,0)==("6" if match else "3")
    assert reads==([] if match else [("pdic",page),("ppp",page)])


class Tree:
    def __init__(self):
        self.writes=[]
        self.present=True
    def exists(self,iid):
        return self.present
    def item(self,iid,option=None,**kw):
        if kw:
            self.writes.append((iid,kw))
        return ("","old","","","","")


@pytest.mark.parametrize("change", ["none","project","page","tree","generation","deleted","empty"])
def test_row_publication_requires_same_project_page_and_tree(change):
    tree=Tree()
    mini=Tree()
    app=NS(project=NS(images=[Path("page.png")]),page_list=tree,
           workspace_mini_page_list=mini,_page_meta_generation=1,
           _page_section_count_text=lambda _: "0",_page_metadata=lambda _: "2",
           _word_fill_status_text=lambda _: "一致",_bookmark_stems=lambda: {"page"},
           _page_list_sort_column=None)
    refresh=[]
    app._schedule_page_cell_overlay_refresh=lambda:refresh.append(True)
    def illustrations(_):
        if change=="project":
            app.project=NS(images=[Path("page.png")])
        elif change=="page":
            app.project.images[0]=Path("new.png")
        elif change=="tree":
            app.page_list=Tree()
        elif change=="generation":
            app._page_meta_generation+=1
        elif change=="deleted":
            tree.present=False
        elif change=="empty":
            app.project.images.clear()
        return "3"
    app._page_illustration_count_text=illustrations
    owner._update_page_row(app,NS(Path=Path),0)
    expected=[("0",{"values":("●","page","0","2","一致","3")})] if change=="none" else []
    assert tree.writes==mini.writes==expected
    assert refresh==([True] if change=="none" else [])
    if change=="tree":
        assert not app.page_list.writes


def test_metadata_callback_does_not_continue_into_replacement_project():
    app=NS(project=NS(images=[Path("a.png"),Path("b.png")]),
           _page_meta_generation=1,_page_meta_job="old")
    calls=[]
    def update(index):
        calls.append(index)
        app.project=NS(images=[Path("new.png"),Path("new2.png")])
    app._update_page_row=update
    app.after=lambda *_:pytest.fail("old inventory scheduled another callback")
    owner._refresh_page_metadata_step(app,None,1,0)
    assert calls==[0]
    assert "_page_meta_directory_index" not in vars(app)


@pytest.mark.parametrize("change", ["project","tree","mini","generation","page","removed","row_deleted"])
def test_main_row_write_cannot_publish_to_replacement_mini(change):
    tree=Tree()
    mini=Tree()
    app=NS(project=NS(images=[Path("page.png")]),page_list=tree,
           workspace_mini_page_list=mini,_page_meta_generation=1,
           _page_section_count_text=lambda _: "0",_page_metadata=lambda _: "2",
           _word_fill_status_text=lambda _: "一致",_bookmark_stems=lambda: set(),
           _page_illustration_count_text=lambda _: "3",_page_list_sort_column=None)
    refresh=[]
    app._schedule_page_cell_overlay_refresh=lambda:refresh.append(True)
    original=tree.item
    def write(iid,option=None,**kw):
        result=original(iid,option,**kw)
        if kw:
            if change=="project":
                app.project=NS(images=[Path("page.png")])
            elif change=="tree":
                app.page_list=Tree()
            elif change=="mini":
                app.workspace_mini_page_list=Tree()
            elif change=="generation":
                app._page_meta_generation+=1
            elif change=="page":
                app.project.images[0]=Path("new.png")
            elif change=="row_deleted":
                tree.present=False
            else:
                del app.page_list
        return result
    tree.item=write
    owner._update_page_row(app,NS(Path=Path),0)
    assert len(tree.writes)==1
    assert not mini.writes and not app.workspace_mini_page_list.writes
    assert refresh==([True] if change=="mini" else [])


def test_retired_inventory_callback_does_not_clear_new_job():
    app=NS(project=NS(images=[Path("a.png"),Path("b.png")]),
           _page_meta_generation=1,_page_meta_job="old")
    def update(_):
        app.project=NS(images=[Path("new.png")])
        app._page_meta_job="new"
    app._update_page_row=update
    app.after=lambda *_:pytest.fail("old inventory scheduled another callback")
    owner._refresh_page_metadata_step(app,None,1,0)
    assert app._page_meta_job=="new"


@pytest.mark.parametrize("change", ["project","job","generation","cache"])
def test_metadata_continuation_rejects_retired_dispatch(monkeypatch,change):
    app=NS(project=NS(images=list(range(20))),_page_meta_generation=1,_page_meta_job="old")
    calls,timers=[],[]
    app._update_page_row=calls.append
    app._refresh_page_metadata_step=lambda g,s:owner._refresh_page_metadata_step(app,None,g,s)
    app.after=lambda delay,callback:timers.append(callback) or "next"
    monkeypatch.setattr(owner,"monotonic",lambda:0.0)
    owner._refresh_page_metadata_step(app,None,1,0)
    assert calls==list(range(8))
    if change=="project":
        app.project=NS(images=list(range(20)))
    elif change=="job":
        app._page_meta_job="new"
    elif change=="generation":
        app._page_meta_generation+=1
    else:
        app._page_meta_directory_index=(1,{})
    timers[0]()
    assert calls==list(range(8))
    assert len(timers)==1
