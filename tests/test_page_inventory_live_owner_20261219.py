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
