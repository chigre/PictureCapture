"""Attached Tk photos must remain owned even when the viewport exceeds the LRU."""
from collections import OrderedDict
from types import SimpleNamespace

from PIL import Image

from picture_capture.ui import page_thumbnails as ui


from picture_capture.thumbnail.tasks import ThumbnailResult


def test_visible_photo_ownership_survives_cache_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(ui, "PHOTO_CACHE_LIMIT", 3)
    monkeypatch.setattr(ui.ImageTk, "PhotoImage", lambda image, **kw: object())
    view = ui.PageThumbnailController.__new__(ui.PageThumbnailController)
    rows = [str(i) for i in range(5)]
    current = list(rows)
    pending = []
    view.app = SimpleNamespace(project=object(), _visible_page_list_iids=lambda: current)
    view.tree = SimpleNamespace(exists=lambda iid: iid in rows, item=lambda *a, **kw: None)
    view._visible_enabled = lambda: True
    view._view_key = lambda index: (index,)
    view._dispatch_jobs = lambda: None
    view._tasks = SimpleNamespace(collect=lambda: list(pending))
    view._worker_pending = {}
    view._worker_failures = {}
    view._warm_done = set()
    view._photos = OrderedDict()
    view._attached = {}
    view._visible_order = list(rows)
    view._generation = 0
    view.width = 40
    for index in range(5):
        with Image.new("RGB", (12, 16)) as image:
            token = (0, (index,))
            view._worker_pending[index] = (index, token)
            pending[:] = [ThumbnailResult(index, index, token, image)]
            view._collect_results()
    assert set(view._attached.values()) <= set(view._photos)
    assert len(view._photos) == 5
    current[:] = ["3", "4"]
    view._render_visible()
    assert set(view._attached) == {"3", "4"}
    assert list(view._photos) == [(2,), (3,), (4,)]
    assert set(view._attached.values()) <= set(view._photos)
