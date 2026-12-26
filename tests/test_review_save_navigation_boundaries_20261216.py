"""Fail closed on unavailable review owners and unconfirmed full-page saves."""
from pathlib import Path
from types import SimpleNamespace
from tkinter import TclError

import pytest

from picture_capture.ui import main_pdic_persistence as persistence
from picture_capture.ui import review_page_lifecycle as lifecycle
from picture_capture.ui import review_page_sync as sync


@pytest.mark.parametrize("error", [TclError, RuntimeError, AttributeError])
@pytest.mark.parametrize("already_saved", [False, True])
def test_unavailable_review_does_not_authorize_navigation(error, already_saved):
    def unavailable():
        raise error("private source path")

    review = SimpleNamespace(winfo_exists=unavailable)
    notes = []
    app = SimpleNamespace(current_page=Path("001.png"), review_window=review,
                          status_var=SimpleNamespace(set=notes.append))
    assert sync.save_review_before_page_change(app, 1, already_saved=already_saved) is None
    assert app.review_window is review
    assert "文字仍保留" in notes[-1] and "private" not in notes[-1]
    sync.refresh_review_after_page_change(app)
    assert app.review_window is review
    assert "未确认" in notes[-1] or "不可确认" in notes[-1]


def test_destroyed_review_allows_navigation():
    app = SimpleNamespace(current_page=Path("001.png"),
                          review_window=SimpleNamespace(winfo_exists=lambda: False))
    assert sync.save_review_before_page_change(app, 1) is False
    assert app.review_window is None


@pytest.mark.parametrize("fail", [False, True])
@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("cache_hit", [False, True])
def test_review_pager_saves_independent_polygon_mode_before_skip_flag(fail, batch, cache_hit):
    calls, notes = [], []
    def save_mode(**kwargs):
        calls.append(("ppp", kwargs))
        if fail:
            raise OSError("private source path")
    parent = SimpleNamespace(current_index=0, _batch_active=batch,
                             polygon_draw_var=SimpleNamespace(get=lambda: True),
                             _save_current_page_by_mode=save_mode,
                             status_var=SimpleNamespace(set=notes.append),
                             change_page=lambda *a, **kw: calls.append(("navigate", kw)))
    review = SimpleNamespace(parent=parent,
                             save=lambda **kw: calls.append(("pdic", kw)) or True,
                             _take_prefetched_page=lambda target: calls.append(("prefetch", target)) or
                             ({"index": target} if cache_hit else None))
    lifecycle.change_page(review, None, 1)
    expected = [("pdic", {"redraw_main": False})]
    if not batch:
        expected.append(("ppp", {"sync_editors": False}))
    if batch or not fail:
        navigation = ({"preloaded": {"index": 1}, "current_already_saved": True,
                       "async_allowed": False} if cache_hit else
                      {"current_already_saved": False, "async_allowed": True})
        expected += [("prefetch", 1), ("navigate", navigation)]
        assert not notes
    else:
        assert "插图保存未确认" in notes[-1] and "private" not in notes[-1]
    assert calls == expected


@pytest.mark.parametrize("entrypoint", ["all", "files"])
@pytest.mark.parametrize("fail", [False, True])
def test_full_save_uses_strict_ppp_and_does_not_report_failed_save(entrypoint, fail):
    calls = []
    page = Path("001.png")
    def ppp(*, strict=False):
        calls.append(("ppp", strict))
        if strict and fail:
            raise OSError("synthetic disk error")
        return False  # unchanged is a valid save result
    app = SimpleNamespace(project=object(), current_page=page, image=object(), current_index=0,
                          guard=lambda: True, save_pdic=lambda **kw: calls.append(("pdic", kw)),
                          _ppp_write_path=lambda p: p.with_suffix(".ppp"),
                          _save_normalized_ppp=ppp, _update_page_row=lambda i: calls.append(("row", i)))
    def save():
        if entrypoint == "all":
            return persistence.save_all(app)
        return persistence._save_current_page_files(app, deps={"pdic_path": lambda p: p.with_suffix(".pdic")})
    if fail:
        with pytest.raises(OSError, match="synthetic disk error"):
            save()
        assert calls[-1] == ("ppp", True)
    else:
        result = save()
        assert ("ppp", True) in calls
        if entrypoint == "files":
            assert result == (page.with_suffix(".pdic"), page.with_suffix(".ppp"))
            assert calls[-1] == ("row", 0)


def test_batch_ownership_preserves_ppp_and_avoids_false_full_save():
    calls, notes = [], []
    app = SimpleNamespace(project=object(), current_page=Path("001.png"), image=object(),
                          _batch_active=True, guard=lambda: True,
                          save_pdic=lambda **kw: calls.append("pdic"),
                          status_var=SimpleNamespace(set=notes.append),
                          _save_normalized_ppp=lambda **kw: pytest.fail("PPP owned by batch"))
    persistence.save_all(app)
    assert calls == ["pdic"] and "暂不保存 PPP" in notes[-1]
    calls.clear()
    with pytest.raises(RuntimeError, match="批量任务"):
        persistence._save_current_page_files(app, deps={"pdic_path": lambda p: p})
    assert not calls
