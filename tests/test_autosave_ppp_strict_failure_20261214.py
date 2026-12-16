"""Autosave must not discard unconfirmed polygon edits or open a modal."""
from types import SimpleNamespace
from pathlib import Path

import pytest

from picture_capture.models import PolygonRegion
from picture_capture.ui import main_pdic_persistence
from picture_capture.ui.controllers import illustration


@pytest.mark.parametrize("after_write", [False, True])
def test_autosave_ppp_failure_retains_polygon_objects_and_rearms(tmp_path, monkeypatch, after_write):
    page = tmp_path / "001.png"
    target = tmp_path / "001.ppp"
    target.write_bytes(b"old")
    region = PolygonRegion("", [(2, 3), (7, 3), (7, 9)])
    regions = [region]
    events = []
    status = []
    app = SimpleNamespace(
        autosave_job="scheduled", autosave_var=SimpleNamespace(get=lambda: True),
        _batch_active=False, project=object(), current_page=page,
        review_window=None, polygons=regions, page_sections=[], current_index=0,
        _get_cached_display_geometry=lambda: None,
        _ppp_write_path=lambda _: target, _ppp_read_path=lambda _: target,
        save_pdic=lambda **kw: events.append("pdic"),
        toggle_autosave=lambda: events.append("rearm"),
        status_var=SimpleNamespace(set=status.append),
        show_error=lambda *args: pytest.fail("autosave must not open a modal"),
        _update_page_row=lambda _: events.append("row"),
    )
    controller = illustration.IllustrationController(app)
    def persist(*, strict=False):
        assert strict is True
        return controller.persist_current(strict=strict)
    app._save_normalized_ppp = persist
    monkeypatch.setattr(illustration, "illustration_labels", lambda *args, **kw: ["P_01|001|xxx"])
    monkeypatch.setattr(illustration, "read_ppp", lambda _: pytest.fail("do not replace live edits from disk"))
    def fail(*args):
        if after_write:
            target.write_bytes(b"new")
        raise OSError("injected writer error")
    monkeypatch.setattr(illustration, "write_ppp", fail)
    main_pdic_persistence.autosave_tick(app, deps={"tk": SimpleNamespace(TclError=RuntimeError)})
    assert app.polygons is regions and app.polygons[0] is region
    assert region.label == "" and region.points == [(2,3), (7,3), (7,9)]
    assert target.read_bytes() == (b"new" if after_write else b"old")
    assert events == ["pdic", "rearm"]
    assert app.autosave_job is None
    assert "自动保存失败" in status[-1] and "插图编辑仍保留" in status[-1]

    # A successful retry publishes the label and refreshes status normally.
    def succeed(*args):
        target.write_bytes(b"new")
        return True
    monkeypatch.setattr(illustration, "write_ppp", succeed)
    main_pdic_persistence.autosave_tick(app, deps={"tk": SimpleNamespace(TclError=RuntimeError)})
    assert app.polygons[0] is region
    assert region.label == "P_01|001|xxx"
    assert events[-3:] == ["pdic", "row", "rearm"]
    assert status[-1].startswith("已自动保存")


def test_empty_ppp_does_not_require_geometry_but_clears_previous_file(tmp_path):
    page = tmp_path / "001.png"
    target = tmp_path / "001.ppp"
    target.write_bytes(b"old polygon")
    app = SimpleNamespace(
        current_page=page, current_index=0, polygons=[],
        _ppp_write_path=lambda _page: target,
        _get_cached_display_geometry=lambda: pytest.fail("empty page has no label geometry"),
    )
    assert illustration.IllustrationController(app).persist_current(strict=True)
    assert target.read_bytes() == b""


@pytest.mark.parametrize("review_pending", [False, True])
def test_ppp_error_reports_text_stage_separately(review_pending):
    notes = []
    review = SimpleNamespace(
        winfo_exists=lambda: True, autosave_commit=lambda: True,
        _r3_autosave_unconfirmed=review_pending, _filter_rows_active=False,
    )

    def fail(**kwargs):
        raise OSError("synthetic PPP failure")

    app = SimpleNamespace(
        autosave_job="scheduled", autosave_var=SimpleNamespace(get=lambda: True),
        _batch_active=False, project=object(), current_page=Path("001.png"),
        review_window=review, _save_normalized_ppp=fail,
        save_pdic=lambda **kwargs: pytest.fail("must not invoke competing writer"),
        toggle_autosave=lambda: None, status_var=SimpleNamespace(set=notes.append),
    )
    main_pdic_persistence.autosave_tick(app, deps={"tk": SimpleNamespace(TclError=RuntimeError)})
    assert "插图自动保存失败" in notes[-1]
    assert ("校对文字尚未确认" in notes[-1]) is review_pending
    assert ("文字保存步骤已完成" in notes[-1]) is not review_pending
