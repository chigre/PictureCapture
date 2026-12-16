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


@pytest.mark.parametrize("after_write", [False, True])
def test_polygon_mouse_release_keeps_edit_and_updates_exact_legacy_file(tmp_path, monkeypatch, after_write):
    from picture_capture.io.formats import read_ppp, write_ppp
    from picture_capture.persistence.project_storage import (
        ppp_read_path_for_image, ppp_write_path_for_image,
    )
    from picture_capture.ui.canvas_pointer_workflow import canvas_left_release

    page = tmp_path / "001.png"
    page.touch()
    target = tmp_path / "001.PpP"
    previous = PolygonRegion("old", [(1, 2), (7, 3), (7, 9)])
    write_ppp(target, [previous], page.stem)
    before = target.read_bytes()
    edited = PolygonRegion("old", [(2, 3), (7, 3), (7, 9)])
    regions = [edited]
    errors, messages = [], []
    app = SimpleNamespace(
        current_page=page, polygons=regions, current_index=0, page_sections=[],
        ref_box_controller=SimpleNamespace(pointer_active=False),
        _preprocess_mode_active=lambda: False, auxiliary_mode_var=SimpleNamespace(get=lambda: False),
        _drag_section_boundary=None, _drag_polygon_vertex=(0, 0), _drag_polygon_edge=None,
        _sync_polygon_label_texts=lambda: None, _ppp_write_path=ppp_write_path_for_image,
        _ppp_read_path=ppp_read_path_for_image, _get_cached_display_geometry=lambda: None,
        _ordered_entries_reading_order=lambda: (), redraw=lambda: None,
        status_var=SimpleNamespace(set=messages.append), show_error=lambda *args: errors.append(args),
    )
    controller = illustration.IllustrationController(app)
    app._illustration_controller_for_call = lambda: controller
    monkeypatch.setattr(controller, "previous_entry_ref", lambda: None)
    monkeypatch.setattr(illustration, "illustration_labels", lambda *a, **kw: ["edited"])

    def fail(*args):
        if after_write:
            write_ppp(*args)
        raise OSError("injected PPP writer failure")

    monkeypatch.setattr(illustration, "write_ppp", fail)
    assert canvas_left_release(app, None, object()) == "break"
    assert app.polygons is regions and app.polygons[0] is edited
    assert edited.points == [(2, 3), (7, 3), (7, 9)]
    assert len(errors) == 1 and "仍保留" in messages[-1]
    if not after_write:
        assert target.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir() if p.suffix.casefold() == ".ppp"] == [target.name]

    monkeypatch.setattr(illustration, "write_ppp", write_ppp)
    assert controller.persist_current(strict=True) is (not after_write)
    assert read_ppp(target)[0].points == edited.points


def test_legacy_polygon_save_refuses_case_collision_without_touching_either_file(tmp_path):
    from picture_capture.io.formats import write_ppp
    from picture_capture.persistence.project_storage import ppp_write_path_for_image

    page = tmp_path / "001.png"
    page.touch()
    upper, lower = page.with_suffix(".PPP"), page.with_suffix(".ppp")
    write_ppp(upper, [PolygonRegion("old", [(1, 1), (4, 1), (4, 4)])], page.stem)
    if lower.exists():
        pytest.skip("case-insensitive volume has only one real target")
    write_ppp(lower, [PolygonRegion("new", [(2, 2), (6, 2), (6, 6)])], page.stem)
    original = upper.read_bytes(), lower.read_bytes()
    with pytest.raises(RuntimeError, match="多个"):
        ppp_write_path_for_image(page)
    assert (upper.read_bytes(), lower.read_bytes()) == original
