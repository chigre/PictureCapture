"""Thumbnail collector owns only native results, including rejected deliveries."""
from collections import OrderedDict
from contextlib import ExitStack
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.thumbnail import tasks
from picture_capture.ui import page_thumbnails as ui


def view(results, monkeypatch):
    v = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    v._tasks = NS(collect=lambda: results)
    v._generation = 0
    v._worker_pending = {r.page_index: (r.ticket,r.identity) for r in results}
    v._worker_failures = {}
    v._warm_done = set()
    v._photos = OrderedDict()
    v._attached = {}
    v._visible_order = [str(r.page_index) for r in results]
    v._visible_enabled = lambda: True
    v._view_key = lambda index: (index,)
    v._dispatch_jobs = lambda: None
    v._trim_photo_cache = lambda: None
    v.width = 40
    v.writes = []
    v.tree = NS(exists=lambda iid: True, item=lambda iid,**kw: v.writes.append((iid,kw)))
    monkeypatch.setattr(ui.ImageTk,"PhotoImage",lambda image,**kw: image.tobytes())
    return v


@pytest.mark.parametrize("reason", ["paint","offscreen","generation","changed_source","disabled",
                                    "cancelled","error","missing_ticket","newer_ticket","photo_failure"])
@pytest.mark.parametrize("owned", [False,True])
def test_collection_releases_private_pixels_and_preserves_borrowed(tmp_path, monkeypatch, reason, owned):
    with Image.new("RGB",(12,16),"red") as image:
        r=tasks.ThumbnailResult(1,0,(0,(0,)),image,
                                error="synthetic" if reason=="error" else None,
                                cancelled=reason=="cancelled",owns_image=owned)
        v=view([r],monkeypatch)
        if reason=="offscreen":
            v._visible_order=[]
        elif reason=="generation":
            v._generation=1
        elif reason=="changed_source":
            v._view_key=lambda _:("new",)
        elif reason=="disabled":
            v._visible_enabled=lambda:False
        elif reason=="missing_ticket":
            v._worker_pending.clear()
        elif reason=="newer_ticket":
            v._worker_pending[0]=(2,(0,(0,)))
        elif reason=="photo_failure":
            def fail(*args,**kw):
                raise OSError("injected upload failure")
            monkeypatch.setattr(ui.ImageTk,"PhotoImage",fail)
        v._collect_results()
        if owned:
            with pytest.raises(ValueError,match="closed"):
                image.getpixel((0,0))
        else:
            assert image.getpixel((0,0))==(255,0,0)
        painted=reason=="paint" or (reason=="missing_ticket" and not owned)
        assert bool(v._attached)==painted
        assert v._worker_pending==({0:(2,(0,(0,)))} if reason=="newer_ticket" else {})


def test_unexpected_first_result_failure_retires_all_collected_private_images(monkeypatch):
    with ExitStack() as stack:
        images=[stack.enter_context(Image.new("RGB",(10,10),"red")) for _ in range(2)]
        results=[tasks.ThumbnailResult(i+1,i,(0,(i,)),im,owns_image=True)
                 for i,im in enumerate(images)]
        v=view(results,monkeypatch)
        def fail(index):
            raise RuntimeError("synthetic identity failure")
        v._view_key=fail
        with pytest.raises(RuntimeError,match="synthetic identity failure"):
            v._collect_results()
        assert v._worker_pending=={}
        for image in images:
            with pytest.raises(ValueError,match="closed"):
                image.getpixel((0,0))


def test_native_task_transfers_ownership_to_collector(tmp_path,monkeypatch):
    image=Image.new("RGB",(12,16),"red")
    monkeypatch.setattr(tasks,"get_page_thumbnail",lambda *_:image)
    pool=tasks.ThumbnailTasks(workers=1)
    try:
        assert pool.submit(0,(0,(0,)),tmp_path,tmp_path/"source.png",{})==1
        pool._pool.shutdown(wait=True)
        result,=pool.collect()
        assert result.owns_image and result.image is image
        pool.shutdown()
        assert image.getpixel((0,0))==(255,0,0)
        tasks.release_owned_thumbnail(result)
        with pytest.raises(ValueError,match="closed"):
            image.getpixel((0,0))
    finally:
        pool.shutdown()
        image.close()
