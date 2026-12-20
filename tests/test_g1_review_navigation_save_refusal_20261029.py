"""G1 fail-first: a refused ReviewWindow save must cancel page navigation.

Exercise real source callbacks with lightweight owners, not textual assertions.
The pre-fix page-sync helper mistakes a False return for a successful save,
while both navigation entry points continue and can discard unsaved text.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from tkinter import TclError

import pytest

from picture_capture.ui.review_page_sync import save_review_before_page_change
from picture_capture.ui import project_session_workflow, review_page_lifecycle
from picture_capture.ui.controllers.page import PageController


class RefusingReview:
    _rendered_page_stem = "001"
    _filter_rows_active = False

    def __init__(self):
        self.attempts = 0

    def winfo_exists(self):
        return True

    def save(self, *, redraw_main=False):
        self.attempts += 1
        return False


def _app_with_refusing_review():
    review = RefusingReview()
    statuses = []
    selections = []
    page = Path("001.png")
    app = SimpleNamespace(
        project=SimpleNamespace(images=[page, Path("002.png")]),
        current_page=page,
        current_index=0,
        _pending_page_index=1,
        _batch_active=False,
        _can_save_current_during_batch_navigation=lambda: True,
        review_window=review,
        status_var=SimpleNamespace(set=statuses.append),
        _set_page_list_selection=lambda idx, **kw: selections.append(idx),
        _invalidate_ui_worker=lambda *_: (_ for _ in ()).throw(
            AssertionError("navigation invalidated current page despite refused save")
        ),
    )
    return app, review, statuses, selections


def _deps():
    # load_page must reject the failed old-page save before reading the target.
    def never(*args, **kwargs):
        raise AssertionError("target page must not be opened after failed review save")
    names = (
        "Image", "ImageTk", "json", "touch_recent_project", "ocr_cache_root",
        "pdic_path", "read_page_sections", "read_pdic", "read_ppp",
        "normalize_page_rgb", "normalize_appearance_mode",
    )
    return SimpleNamespace(**{name: never for name in names})


def test_refused_save_is_not_treated_as_committed_review():
    app, review, _, _ = _app_with_refusing_review()
    result = save_review_before_page_change(app, 1)
    assert result is None, "None is the fail-closed review-save outcome"
    assert review.attempts == 1


def test_main_load_page_cancels_on_refused_review_save():
    app, review, statuses, selections = _app_with_refusing_review()
    result = project_session_workflow.load_page(app, _deps(), 1)
    assert result is False
    assert app.current_index == 0
    assert app.current_page == Path("001.png")
    assert app._pending_page_index is None
    assert selections == [0]
    assert statuses
    assert review.attempts == 1


def test_review_pager_does_not_preload_or_request_next_page_on_refused_save():
    calls = []
    parent = SimpleNamespace(
        current_index=0,
        change_page=lambda *args, **kw: calls.append(("change", args, kw)),
    )
    review = SimpleNamespace(
        parent=parent,
        save=lambda **kw: False,
        _take_prefetched_page=lambda *_: calls.append(("prefetch",)) or {},
    )
    assert review_page_lifecycle.change_page(review, None, 1) is None
    assert calls == []


def test_page_controller_reports_refused_synchronous_load(tmp_path):
    # A navigation request must not claim success after the underlying load
    # explicitly refused to abandon a dirty ReviewWindow.
    page = Path("001.png")
    app = SimpleNamespace(
        project=SimpleNamespace(images=[page, Path("002.png")]),
        current_index=0,
        _pending_page_index=None,
        _batch_active=False,
        image=object(),
        load_page=lambda *_a, **_kw: False,
    )
    assert PageController(app).change_page(1, async_allowed=False) is False

def test_main_page_navigation_does_not_republish_committed_review_pdic(monkeypatch, tmp_path):
    from picture_capture.proofreading import transactions

    # Stop at the independent target recovery boundary, after old-page
    # persistence. Do not mock away the real load_page or review dispatch.
    for has_review, polygon, batch_pdic, permissions, expected, review_expected in (
        (True, False, False, None, [], [False]),
        (True, True, False, None, [False], [False]),
        (True, True, True, None, [], [False]),
        (False, False, False, None, [True], []),
        # A worker-owned page must not commit either foreground text view.
        (True, False, False, (False,), [], []),
        # Permission may change after the initial page-navigation check.
        (False, False, False, (True, False), [], []),
    ):
        app, review, _, selections = _app_with_refusing_review()
        app.project.root = tmp_path
        calls, recovered, review_calls = [], [], []
        app.image = object()
        if permissions is not None:
            app._batch_active = True
            remaining = iter(permissions)
            app._can_save_current_during_batch_navigation = lambda: next(remaining)
        app._invalidate_ui_worker = lambda *_: None
        app._flush_deferred_page_save = lambda: None
        app._preprocess_mode_active = lambda: False
        app.polygon_draw_var = SimpleNamespace(get=lambda: polygon)
        app._batch_allow_pdic_edits = batch_pdic
        app._save_current_page_by_mode = lambda *, sync_editors: calls.append(sync_editors)
        review.save = lambda *, redraw_main: review_calls.append(redraw_main) or True
        if not has_review:
            app.review_window = None
        deps = _deps()
        deps.ocr_cache_root = lambda root: root
        monkeypatch.setattr(
            transactions, "recover_pending_for_page",
            lambda page, **_kw: recovered.append(page) or False,
        )
        assert project_session_workflow.load_page(app, deps, 1) is False
        assert selections == [0]
        assert calls == expected
        assert review_calls == review_expected
        assert recovered == [Path("002.png")]
        assert app.current_index == 0  # Actual recovery refusal still blocks navigation.

def test_preloaded_page_uses_recovered_disk_words_and_reports_recovery_refusal(
    tmp_path, monkeypatch,
):
    from PIL import Image
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import Entry
    from picture_capture.persistence.project_storage import simplified_review_path_for_image
    from picture_capture.proofreading import transactions
    from picture_capture.ui import review_page_sync

    def noop(*_args, **_kw):
        pass

    for state in ("mixed", "foreign", "invalid"):
        directory = tmp_path / state
        directory.mkdir()
        first, target = directory / "001.png", directory / "002.png"
        Image.new("RGB", (40, 60), "white").save(first)
        Image.new("RGB", (40, 60), "white").save(target)
        image_bytes = target.read_bytes()
        pdic = pdic_path(target)
        write_pdic(pdic, [Entry("before", 10, 20)], 40, (target.stem, "@", "@"))
        before = pdic.read_bytes()
        after = before.replace(b"before", b"after")
        assert before != after
        companion = simplified_review_path_for_image(target)
        companion.parent.mkdir(parents=True, exist_ok=True)
        companion.write_bytes(b"old companion")
        marker = transactions._stage_recovery(target, [
            ("pdic", before, after),
            ("simplified", b"old companion", b"new companion"),
        ])
        transactions._publish(pdic, after)
        preloaded = {
            "index": 1, "project_root": str(directory),
            "image": Image.new("RGB", (40, 60), "white"),
            "entries": read_pdic(pdic), "review_crops": [object()],
        }
        assert preloaded["entries"][0].word == "after"
        if state == "foreign":
            pdic.write_bytes(b"independent human modification")
        elif state == "invalid":
            marker.write_bytes(b"invalid marker")

        app, _, statuses, selections = _app_with_refusing_review()
        app.project = SimpleNamespace(root=directory, images=[first, target])
        app.current_page = first
        app._review_opencc_pending_page = first
        app._pending_page_index = None
        app.image = Image.new("RGB", (40, 60), "white")
        app.review_window = None
        app.entries = [Entry("first page", 10, 20)]
        app._invalidate_ui_worker = app._flush_deferred_page_save = noop
        app._preprocess_mode_active = lambda: False
        app._auxiliary_controller = app.ref_box_controller = SimpleNamespace(load_page=noop)
        app._sort_entries_reading_order = app._restore_entry_ocr_metadata = noop
        app._load_ocr_review_candidates = noop
        app._review_controller_for_call = lambda: SimpleNamespace(load_ocr_review_candidates=noop)
        app._ppp_read_path = lambda page: page.with_suffix(".ppp")
        app.image_metadata_status_var = SimpleNamespace(set=noop)
        app.settings = SimpleNamespace(bottom_y=0)
        app.view_scale = 1.0
        app.canvas = SimpleNamespace(xview_moveto=noop, yview_moveto=noop)
        app._current_page_quality_text = lambda: ""
        app._pending_section_editor_index = None
        app.update_idletasks = app.sync_quick_settings = app._update_view_zoom_label = noop
        app.redraw = app._set_idle_cursor_status = app._restore_workspace_layout = noop
        app._save_session_state = noop
        refreshed = []
        monkeypatch.setattr(review_page_sync, "refresh_review_after_page_change",
                            lambda _app, payload: refreshed.append(payload))
        deps = _deps()
        deps.Image = Image
        deps.ocr_cache_root = lambda root: root
        deps.pdic_path, deps.read_pdic = pdic_path, read_pdic
        deps.read_page_sections = deps.read_ppp = lambda _path: []
        deps.normalize_page_rgb = lambda image: image.copy()
        deps.touch_recent_project = noop

        app.load_page = lambda index, **kw: project_session_workflow.load_page(
            app, deps, index, **kw,
        )
        assert PageController(app).change_page(
            1, preloaded=preloaded, current_already_saved=True, async_allowed=False,
        ) is (state == "mixed")
        assert target.read_bytes() == image_bytes
        if state == "mixed":
            assert app.current_page == target
            assert [row.word for row in app.entries] == ["before"]
            assert pdic.read_bytes() == before
            assert companion.read_bytes() == b"old companion"
            assert not marker.exists()
            assert refreshed == [None]  # Discard crops from the interrupted state.
            assert selections == [1]
            assert "上一页原词已保存" in statuses[-1] and "OpenCC不可用" in statuses[-1]
        else:
            assert app.current_page == first and app.current_index == 0
            assert [row.word for row in app.entries] == ["first page"]
            assert marker.exists() and not refreshed
            assert selections == [0]
            assert "OpenCC不可用" not in statuses[-1]
            assert pdic.read_bytes() == (b"independent human modification"
                                         if state == "foreign" else after)
        app.image.close()
        preloaded["image"].close()


@pytest.mark.parametrize("key", [
    "_filter_save_running", "_filter_pending_changes", "_filter_save_uncertain_pages",
    "_filter_save_launch_failed", "_pending_manual_override_path",
    "_pending_manual_override_payload", "_pending_manual_override_origin",
])
@pytest.mark.parametrize("batch", [False, True])
def test_skip_current_save_cannot_discard_pending_review(tmp_path, key, batch):
    app, review, statuses, selections = _app_with_refusing_review()
    if key.startswith("_filter"):
        review._filter_rows_active = True
        setattr(review, key, True)
    else:
        setattr(app, key, object())
    app._batch_active = batch
    app._can_save_current_during_batch_navigation = lambda: not batch
    assert project_session_workflow.load_page(
        app, _deps(), 1, skip_current_save=not batch,
    ) is False
    assert review.attempts == 0
    assert app.current_index == 0 and app.current_page == Path("001.png")
    assert app._pending_page_index is None and selections == [0]
    assert statuses


@pytest.mark.parametrize("stage", ["review", "deferred", "mode"])
@pytest.mark.parametrize("error", [OSError, RuntimeError, ValueError, TclError])
def test_save_exception_restores_selection_without_loading_target(stage, error):
    app, review, statuses, selections = _app_with_refusing_review()
    app.image = object()
    app._invalidate_ui_worker = lambda *_: None
    app._flush_deferred_page_save = lambda: None
    app._preprocess_mode_active = lambda: False
    app.polygon_draw_var = SimpleNamespace(get=lambda: False)
    def fail(*args, **kwargs):
        raise error("private path / secret word")
    if stage == "review":
        review.save = fail
    elif stage == "deferred":
        review.save = lambda **kw: True
        app._flush_deferred_page_save = fail
    else:
        app.review_window = None
        app._save_current_page_by_mode = fail
    assert project_session_workflow.load_page(app, _deps(), 1) is False
    assert app.current_index == 0 and app.current_page == Path("001.png")
    assert app._pending_page_index is None and selections == [0]
    assert statuses and "private" not in statuses[-1] and "secret" not in statuses[-1]


@pytest.mark.parametrize("source", ["image", "pdic", "ppp", "section", "ocr"])
@pytest.mark.parametrize("stage", ["after_decode", "during_old_save"])
def test_changed_async_source_refuses_before_live_page_commit(tmp_path, monkeypatch, source, stage):
    from PIL import Image
    from picture_capture.io.formats import pdic_path
    from picture_capture.persistence import project_storage as storage
    from picture_capture.proofreading import transactions
    from picture_capture.ui.page_load_freshness import page_load_source_stamp

    app, review, statuses, selections = _app_with_refusing_review()
    first, target = tmp_path / "001.png", tmp_path / "002.png"
    Image.new("RGB", (12, 16), "white").save(target)
    app.project.root = tmp_path
    app.project.images = [first, target]
    app.current_page = first
    app.review_window = None
    app.image = object()
    app._invalidate_ui_worker = lambda *_: None
    app._flush_deferred_page_save = lambda: None
    app._preprocess_mode_active = lambda: False
    app._save_current_page_by_mode = lambda **kw: None
    deps = _deps()
    deps.pdic_path = pdic_path
    deps.ppp_read_path_for_image = storage.ppp_read_path_for_image
    deps.ocr_cache_root = storage.ocr_cache_root
    monkeypatch.setattr(transactions, "_marker_present", lambda *_: False)
    monkeypatch.setattr(transactions, "recover_pending_for_page", lambda *a, **kw: True)
    stamp = page_load_source_stamp(
        target, tmp_path, pdic_path=pdic_path,
        ppp_read_path=storage.ppp_read_path_for_image, ocr_root=storage.ocr_cache_root,
    )
    assert stamp is not None
    changed = {
        "image": target, "pdic": pdic_path(target),
        "ppp": storage.ppp_read_path_for_image(target),
        "section": storage.page_sections_read_path_for_image(target),
        "ocr": storage.ocr_cache_root(tmp_path) / "002.json",
    }[source]

    def mutate(**kwargs):
        changed.parent.mkdir(parents=True, exist_ok=True)
        if source == "image":
            Image.new("RGB", (14, 17), "black").save(changed)
        else:
            changed.write_bytes(b"new")

    if stage == "after_decode":
        mutate()
    else:
        app._save_current_page_by_mode = mutate
    assert project_session_workflow.load_page(
        app, deps, 1, preloaded={"page_load_source_stamp": stamp},
    ) is False
    assert app.current_page == first and app.current_index == 0
    assert app._pending_page_index is None and selections == [0]
    assert "无法核验" in statuses[-1]


def test_already_saved_review_cannot_discard_failed_ppp_when_draw_mode_off():
    app, review, statuses, selections = _app_with_refusing_review()
    app._pending_ppp_page = app.current_page
    app.polygon_draw_var = SimpleNamespace(get=lambda: False)

    def fail(*, strict):
        assert strict
        raise OSError("disk full")
    app._save_normalized_ppp = fail
    assert project_session_workflow.load_page(app, _deps(), 1, skip_current_save=True) is False
    assert review.attempts == 0 and selections == [0]
    assert app.current_page == app._pending_ppp_page == Path("001.png")
    assert "PPP" in statuses[-1]



def test_review_prefetch_miss_requests_background_load_without_old_save_permission():
    calls = []
    parent = SimpleNamespace(current_index=0, _pending_page_index=None,
                             change_page=lambda *a, **kw: calls.append(("change", a, kw)))
    view = SimpleNamespace(parent=parent,
        save=lambda **kw: calls.append(("save", kw)) or True,
        _take_prefetched_page=lambda index: calls.append(("cache", index)) or None)
    review_page_lifecycle.change_page(view, None, 1)
    assert calls == [
        ("save", {"redraw_main": False}),
        ("cache", 1),
        ("change", (1,), {"current_already_saved": False, "async_allowed": True}),
    ]


def test_pending_review_navigation_does_not_consume_cache_for_wrong_relative_target():
    calls = []
    parent = SimpleNamespace(current_index=0, _pending_page_index=2,
                             change_page=lambda *a, **kw: calls.append((a, kw)))
    view = SimpleNamespace(parent=parent, save=lambda **kw: True,
        _take_prefetched_page=lambda index: pytest.fail("wrong relative cache target"))
    review_page_lifecycle.change_page(view, None, 1)
    assert calls == [((1,), {"current_already_saved": False, "async_allowed": True})]


@pytest.mark.parametrize("late_save", [True, False])
def test_review_cache_miss_rechecks_live_edit_at_background_commit(tmp_path, monkeypatch, late_save):
    """Use the real controller/commit boundary, with a held worker delivery."""
    from PIL import Image
    from picture_capture.proofreading import transactions
    from picture_capture.ui.controllers import page as owner

    app, review, statuses, selections = _app_with_refusing_review()
    first, target = tmp_path / "001.png", tmp_path / "002.png"
    with Image.new("RGB", (32, 48), "white") as scan:
        scan.save(target)
    app.project = SimpleNamespace(root=tmp_path, images=[first, target])
    app.current_page = first
    app._pending_page_index = None
    app.image = object()
    app.view_scale = 1.0
    app.appearance_mode = "light"
    app._invalidate_ui_worker = lambda *_: None
    app._flush_deferred_page_save = lambda: None
    app._preprocess_mode_active = lambda: False
    app.polygon_draw_var = SimpleNamespace(get=lambda: False)
    jobs, saved, recovered = [], [], []
    app._start_ui_worker = lambda *args: jobs.append(args) or 1
    app._save_current_page_by_mode = lambda **kw: pytest.fail("review owns old page text")
    review.text = "initial"
    def save(**kw):
        saved.append(review.text)
        return len(saved) == 1 or late_save
    review.save = save
    review.parent = app
    review._take_prefetched_page = lambda _: None
    controller = PageController(app)
    app.change_page = controller.change_page
    deps = _deps()
    deps.ocr_cache_root = lambda root: root
    app.load_page = lambda index, **kw: project_session_workflow.load_page(app, deps, index, **kw)
    monkeypatch.setattr(transactions, "recover_pending_for_page",
                        lambda page, **kw: recovered.append(page) or False)
    review_page_lifecycle.change_page(review, None, 1)
    assert saved == ["initial"] and app.current_page == first
    assert app._pending_page_index == 1 and len(jobs) == 1
    _, work, done, _ = jobs[0]
    payload = work()
    review.text = "edited while loading"
    try:
        done(payload)
        assert saved == ["initial", "edited while loading"]
        assert recovered == ([target] if late_save else [])
        assert app.current_page == first and app._pending_page_index is None
        assert selections == [0]
    finally:
        payload.release_unadopted()
