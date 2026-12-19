"""Both optional inventory paths defer to an empty actionable Review editor."""
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui import review_initial_priority as priority
from picture_capture.ui import page_thumbnails as thumbnails
from picture_capture.ui import page_index_workflow as inventory


@pytest.mark.parametrize("focused", [False, True])
@pytest.mark.parametrize("state", ["direct", "prefetch", "scan", "save", "painted", "closed", "idle"])
def test_foreground_priority_shared_by_inventory_and_thumbnail_scheduler(monkeypatch, focused, state):
    review = NS(_filter_rows_active=focused, _prefetch_closed=state=="closed",
                _review_render_worker_key="review-render-123",
                vars=[object()] if state=="painted" and not focused else [],
                filter_vars=[object()] if state=="painted" and focused else [])
    direct = f"focused-filter-render-{id(review)}" if focused else review._review_render_worker_key
    active = ({direct} if state in ("direct","painted","closed") else
              {f"focused-filter-{state}-{id(review)}"} if state!="idle" else set())
    expected = state=="direct"
    assert priority.review_foreground_crop_pending(review,active.__contains__)==expected
    app = NS(review_window=review, _ui_worker_key_active=active.__contains__,
             project=NS(images=list(range(20))), _page_meta_generation=1,
             _page_meta_job=None)
    controller = thumbnails.PageThumbnailController.__new__(thumbnails.PageThumbnailController)
    controller.app = app
    assert controller._foreground_page_work_pending()==expected
    calls, timers = [], []
    app._update_page_row = calls.append
    app.after = lambda delay, callback:timers.append((delay,callback)) or "timer"
    monkeypatch.setattr(inventory,"monotonic",lambda:0.0)
    inventory._refresh_page_metadata_step(app,None,1,0)
    assert calls==list(range(1 if expected else 8))
    assert timers[0][0]==(48 if expected else 12)


def test_focused_priority_ignores_old_ordinary_render_and_releases_after_paint():
    review=NS(_filter_rows_active=True,_review_render_worker_key="review-render-123",
              vars=[],filter_vars=[])
    active={review._review_render_worker_key}
    assert not priority.review_foreground_crop_pending(review,active.__contains__)
    active.add(f"focused-filter-render-{id(review)}")
    assert priority.review_foreground_crop_pending(review,active.__contains__)
    review.filter_vars.append(object())
    assert not priority.review_foreground_crop_pending(review,active.__contains__)
    assert not priority.review_foreground_crop_pending(None,active.__contains__)
    assert not priority.review_foreground_crop_pending(review,None)
