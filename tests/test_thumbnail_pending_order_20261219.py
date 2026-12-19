"""Only pending thumbnail work is materialized, with identical priority order."""
from random import Random
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui import page_thumbnails as ui


@pytest.mark.parametrize("count", [0,1,20,1000,10000])
@pytest.mark.parametrize("ratio", [0,.5,1])
def test_pending_priority_matches_full_order_then_filter(count,ratio):
    rng=Random(541)
    rows=list(range(count))
    rng.shuffle(rows)
    displayed=tuple(map(str,rows[::2]))+("bad","-1",str(count), "0", "0")
    done=set(rng.sample(range(count),int(count*ratio)))
    before=set(done)
    for current in (-1,0,count//2,count-1,count):
        expected=[i for i in ui.prioritized_page_indices(count,current,displayed) if i not in done]
        assert ui._pending_priority_indices(count,current,displayed,done)==expected
    assert done==before


def test_completed_pivot_still_determines_wrap_order():
    assert ui._pending_priority_indices(6,3,("2","4","1","3","5","0"),{3,0})==[5,2,4,1]
    # The pivot is absent from Treeview but remains in project-order fallback.
    assert ui._pending_priority_indices(6,3,("2","4"),{3})==[5,2,4,0,1]


def test_rebuild_uses_pending_order_without_materializing_legacy_list(monkeypatch):
    preview=ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    preview.app=NS(current_index=8,_page_list_sort_column="page",_page_list_sort_descending=True)
    displayed=tuple(str(i) for i in range(10000,-1,-1))
    project=NS(images=range(10001))
    preview.tree=NS(get_children=lambda _:displayed)
    preview._warm_priority_key=None
    preview._warm_done=set(range(8000))
    expected=[i for i in ui.prioritized_page_indices(len(project.images),8,displayed)
              if i not in preview._warm_done]
    monkeypatch.setattr(ui,"prioritized_page_indices",lambda *_:pytest.fail("full order materialized"))
    preview._rebuild_warm_order(project)
    assert preview._warm_order==expected
    assert preview._warm_cursor==0
    assert preview._warm_priority_key==preview._warm_priority(project)


def test_random_pending_order_parity():
    rng=Random(82)
    for _ in range(250):
        count=rng.randrange(1,200)
        current=rng.randrange(-1,count+1)
        displayed=[str(rng.randrange(-1,count+1)) if rng.random()>.1 else "bad"
                   for _ in range(rng.randrange(0,count*2))]
        done=set(rng.sample(range(count),rng.randrange(count+1)))
        assert ui._pending_priority_indices(count,current,displayed,done)==[
            i for i in ui.prioritized_page_indices(count,current,displayed) if i not in done
        ]
