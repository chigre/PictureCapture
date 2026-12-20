from __future__ import annotations

import ast
import pytest
from tkinter import TclError
from pathlib import Path
from types import SimpleNamespace

from picture_capture.ui.controllers.page import PageController


ROOT = Path(__file__).resolve().parents[1]


class _Status:
    def __init__(self) -> None:
        self.value = ""

    def set(self, value: str) -> None:
        self.value = value


class _PageList:
    def __init__(self, selection=("2",), focus="2") -> None:
        self._selection = selection
        self._focus = focus

    def selection(self):
        return self._selection

    def focus(self):
        return self._focus


def test_page_controller_has_no_reverse_app_dependency() -> None:
    import picture_capture.ui.controllers.page as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "picture_capture.app" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "picture_capture.app"}


def test_page_selection_routes_through_controller_request() -> None:
    app = SimpleNamespace(
        _batch_active=False,
        _batch_foreground_pages=False,
        _batch_allow_page_navigation=False,
        current_index=1,
        _pending_page_index=None,
        page_list=_PageList(),
        status_var=_Status(),
    )
    controller = PageController(app)
    requested: list[int] = []
    controller.request_page_load = lambda index, **_kwargs: requested.append(index) or True

    controller.on_page_select(None)

    assert requested == [2]


def test_page_selection_batch_guard_keeps_current_page_selected() -> None:
    selected: list[tuple[int, bool]] = []
    app = SimpleNamespace(
        _batch_active=True,
        _batch_foreground_pages=False,
        _batch_allow_page_navigation=False,
        current_index=3,
        _pending_page_index=None,
        page_list=_PageList(),
        status_var=_Status(),
        _set_page_list_selection=lambda index, ensure_visible=False: selected.append(
            (index, ensure_visible)
        ),
    )
    controller = PageController(app)

    controller.on_page_select(None)

    assert selected == [(3, False)]
    assert "暂不允许切换页面" in app.status_var.value


def test_rejected_selection_followup_event_does_not_restore_again() -> None:
    page_list = _PageList(selection=("8",), focus="8")
    restored = []
    app = SimpleNamespace(
        _batch_active=True,
        _batch_foreground_pages=False,
        _batch_allow_page_navigation=False,
        current_index=3,
        _pending_page_index=None,
        page_list=page_list,
        status_var=_Status(),
    )

    def restore(index: int, *, ensure_visible: bool = True) -> None:
        restored.append((index, ensure_visible))
        page_list._selection = (str(index),)

    app._set_page_list_selection = restore
    controller = PageController(app)
    controller.on_page_select(None)
    controller.on_page_select(None)  # Tk emits another event for restoration.
    assert restored == [(3, False)]


def test_selection_restore_avoids_empty_selection_and_duplicate_events() -> None:
    source = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    page_source = (ROOT / "src/picture_capture/ui/page_index_workflow.py").read_text(encoding="utf-8")
    block = page_source.split("def _set_page_list_selection(", 1)[1].split("\ndef _clear_lined_cell_overlays(", 1)[0]
    assert "stale = tuple(value for value in selected if value != iid)" in block
    assert "tree = self.page_list" in block
    assert "if stale and owns_view():" in block
    assert "tree.selection_remove(*stale)" in block
    assert "if iid not in selected and owns_view():" in block
    assert "tree.selection_set(iid)" in block


def test_change_page_uses_controller_async_request_before_core_load() -> None:
    app = SimpleNamespace(
        _batch_active=False,
        _batch_foreground_pages=False,
        _batch_allow_page_navigation=False,
        project=SimpleNamespace(images=[object(), object(), object()]),
        current_index=1,
        _pending_page_index=None,
        status_var=_Status(),
    )
    controller = PageController(app)
    requested: list[tuple[int, bool]] = []
    controller.request_page_load = lambda index, **kwargs: requested.append(
        (index, bool(kwargs.get("current_already_saved", False)))
    ) or True

    assert controller.change_page(1, current_already_saved=True) is True
    assert requested == [(2, True)]


def test_page_controller_wiring_keeps_picture_capture_app_compatibility_methods() -> None:
    app = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    project_session = (ROOT / "src/picture_capture/ui/project_session_workflow.py").read_text(encoding="utf-8")
    controller = (
        ROOT / "src" / "picture_capture" / "ui" / "controllers" / "page.py"
    ).read_text(encoding="utf-8")

    imports = app[:app.index("class PictureCaptureApp")]
    assert "PageController" in imports
    startup = (ROOT / "src/picture_capture/ui/main_app_initialization.py").read_text(encoding="utf-8")
    assert "_main_app_initialization.initialize_main_app(" in app
    assert "self.page_controller = PageController(self)" in startup
    assert startup.index("self.page_controller = PageController(self)") < startup.index("self._build_ui()")

    app_start = app.index("class PictureCaptureApp")
    select_start = app.index("    def on_page_select(", app_start)
    request_start = app.index("    def _request_page_load(", select_start)
    load_start = app.index("    def load_page(", request_start)
    change_start = app.index("    def change_page(", load_start)
    after_change = app.index("\n    def ", change_start + 10)

    assert "self.page_controller.on_page_select" in project_session[project_session.index("def on_page_select("):project_session.index("def _request_page_load(")]
    assert "_project_session.on_page_select(" in app[select_start:request_start]
    assert "self.page_controller.request_page_load" in project_session[project_session.index("def _request_page_load("):project_session.index("def load_page(")]
    assert "_project_session._request_page_load(" in app[request_start:load_start]
    assert "self.page_controller.change_page" in app[change_start:after_change]

    # The page-state transaction now has one physical project-session owner.
    assert "_project_session.load_page(" in app[load_start:change_start]
    load_block = project_session[project_session.index("def load_page("):]
    assert "self.current_index = index" in load_block
    assert "self.redraw()" in load_block

    # Background decoding/preload ownership has moved to the controller.
    assert "decoded = decode_observed_page(" in controller
    assert "should_continue=can_prepare" in controller
    assert "if decoded is None:" in controller
    assert "image, source_dpi, grayscale = decoded" in controller
    assert "page, before, open_image=capture.open if capture.enabled else Image.open, dpi=image_dpi" in controller
    assert 'app._start_ui_worker("page-load"' in controller

def test_async_page_payload_keeps_worker_theme_after_live_appearance_change(tmp_path, monkeypatch):
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    first, target = tmp_path / "001.png", tmp_path / "002.png"
    Image.new("RGB", (24, 32), "white").save(target)
    before = target.read_bytes()
    monkeypatch.setattr(owner, "read_observed_pdic", lambda _path, _expected: [])
    monkeypatch.setattr(owner, "read_observed_ppp", lambda _path, _expected: [])
    monkeypatch.setattr(owner, "ocr_cache_root", lambda root: root)
    monkeypatch.setattr(owner, "ppp_read_path_for_image", lambda path: path.with_suffix(".ppp"))
    for produced, live in (("dark", "dark"), ("dark", "light"), ("light", "dark")):
        jobs, loaded = [], []
        app = SimpleNamespace(
            project=SimpleNamespace(root=tmp_path, images=[first, target]),
            current_index=0, image=None, _pending_page_index=None,
            view_scale=1.0, appearance_mode=produced, status_var=_Status(),
            _start_ui_worker=lambda *args: jobs.append(args),
            load_page=lambda _index, **kw: loaded.append(kw["preloaded"]),
        )
        assert PageController(app).request_page_load(1)
        _, worker, done, _failed = jobs[0]
        app.appearance_mode = live
        payload = worker()
        done(payload)
        assert loaded == [payload]
        assert payload["appearance_mode"] == produced
        assert payload["display_image"].getpixel((0, 0)) == (
            (28, 28, 28) if produced == "dark" else (255, 255, 255)
        )
        assert payload["image"].getpixel((0, 0)) == (255, 255, 255)
        assert target.read_bytes() == before
        payload["image"].close()
        payload["display_image"].close()


def _async_navigation_scene(tmp_path):
    jobs, loaded, errors, selections = [], [], [], []
    pages = [tmp_path / f"{index:03}.png" for index in range(3)]
    app = SimpleNamespace(
        project=SimpleNamespace(root=tmp_path, images=pages),
        current_index=0, image=object(), _pending_page_index=None,
        view_scale=1.0, appearance_mode="light", status_var=_Status(),
        _start_ui_worker=lambda *args: jobs.append(args),
        _invalidate_ui_worker=lambda *_: None,
        _set_page_list_selection=lambda index, **kw: selections.append(index),
        load_page=lambda index, **kw: loaded.append((index, kw)),
        show_error=lambda *args: errors.append(args),
    )
    return PageController(app), app, jobs, loaded, errors, selections


@pytest.mark.parametrize("kind", ["different", "same_force", "cancel", "project", "target_replaced"])
@pytest.mark.parametrize("callback", ["done", "failed"])
def test_stale_async_navigation_callback_cannot_change_new_request(tmp_path, kind, callback, capsys):
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    assert controller.request_page_load(1)
    _, _, done, failed = jobs[0]
    if kind == "different":
        controller.request_page_load(2)
    elif kind == "same_force":
        controller.request_page_load(1, force=True)
    elif kind == "cancel":
        controller.request_page_load(0)
    elif kind == "project":
        app.project = SimpleNamespace(root=tmp_path, images=list(app.project.images))
    else:
        app.project.images[1] = app.project.images[2]
    before = app._pending_page_index, app.status_var.value, list(selections)
    if callback == "done":
        done({"old": True})
    else:
        failed(OSError("old"), "OLD DETAIL")
    assert not loaded and not errors
    assert (app._pending_page_index, app.status_var.value, selections) == before
    assert "OLD DETAIL" not in capsys.readouterr().out


def test_current_async_decode_failure_restores_committed_selection(tmp_path):
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    assert controller.request_page_load(1)
    _, _, _, failed = jobs[0]
    failure = OSError("synthetic decode failure")
    failed(failure, "")
    assert not loaded
    assert errors == [("加载页面失败：001.png", failure)]
    assert app._pending_page_index is None and selections == [0]


def test_duplicate_async_completion_cannot_load_twice(tmp_path):
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    assert controller.request_page_load(1, reset_zoom=True, current_already_saved=True)
    _, _, done, failed = jobs[0]
    payload = {"current": True}
    done(payload)
    done(payload)
    failed(OSError("duplicate"), "")
    assert loaded == [(1, {"reset_zoom": True, "preloaded": payload, "skip_current_save": True})]
    assert not errors and not selections and app._pending_page_index is None


@pytest.mark.parametrize("fault", [-1, OSError, RuntimeError, TclError])
def test_rejected_page_launch_clears_pending_and_permits_retry(tmp_path, fault):
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)

    def reject(*args):
        jobs.append(args)
        if isinstance(fault, int):
            return fault
        raise fault("private path")

    app._start_ui_worker = reject
    assert controller.request_page_load(1) is False
    assert app._pending_page_index is None and selections == [0]
    assert "请重试" in app.status_var.value and "private path" not in app.status_var.value
    _, _, done, failed = jobs[-1]
    done({})
    failed(OSError("late"), "")
    assert not loaded and not errors
    app._start_ui_worker = lambda *args: jobs.append(args) or 3
    assert controller.request_page_load(1) is True
    assert len(jobs) == 2 and app._pending_page_index == 1
    jobs[-1][2]({"retry": True})
    assert len(loaded) == 1 and app._pending_page_index is None


@pytest.mark.parametrize("prior_target", [1, 2])
def test_rejected_replacement_does_not_revive_previous_request(tmp_path, prior_target):
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    assert controller.request_page_load(prior_target)
    _, _, old_done, old_failed = jobs[0]
    app._start_ui_worker = lambda *args: -1
    assert controller.request_page_load(1, force=True) is False
    old_done({})
    old_failed(RuntimeError("late"), "")
    assert not loaded and not errors and app._pending_page_index is None
    assert selections == [0]


@pytest.mark.parametrize("generation", [None, 1, 5])
def test_accepted_page_launch_still_completes(tmp_path, generation):
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)

    def start(*args):
        jobs.append(args)
        return generation

    app._start_ui_worker = start
    assert controller.request_page_load(1)
    assert app._pending_page_index == 1
    jobs[-1][2]({"ok": True})
    assert len(loaded) == 1 and app._pending_page_index is None
    assert not errors and not selections


def test_rejected_page_launch_clears_pending_during_tk_teardown(tmp_path):
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    app._start_ui_worker = lambda *args: -1

    def destroyed(*args, **kwargs):
        raise TclError("destroyed")

    app._set_page_list_selection = destroyed
    assert controller.request_page_load(1) is False
    assert app._pending_page_index is None


@pytest.mark.parametrize("changed", [False, True])
def test_async_worker_stamps_sources_before_and_after_decode(tmp_path, monkeypatch, changed):
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    page = app.project.images[1]
    Image.new("RGB", (12, 16), "white").save(page)
    pdic = page.with_suffix(".pdic")
    pdic.write_bytes(b"old")
    monkeypatch.setattr(owner, "pdic_path", lambda _: pdic)

    def read(path, _expected):
        if changed:
            path.write_bytes(b"new longer record")
        return []

    monkeypatch.setattr(owner, "read_observed_pdic", read)
    assert controller.request_page_load(1)
    payload = jobs[0][1]()
    try:
        assert (payload["page_load_source_stamp"] is None) is changed
    finally:
        payload["image"].close()
        payload["display_image"].close()


def test_superseded_navigation_workers_skip_decode(tmp_path, monkeypatch):
    from PIL import Image
    from picture_capture.ui.controllers import page as owner
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    for page in app.project.images:
        Image.new("RGB", (24, 32), "white").save(page)
    real_open = owner.Image.open
    opened = []
    def observe(source, *args, **kwargs):
        import os
        info = os.fstat(source.fileno())
        opened.append((info.st_dev, info.st_ino))
        return real_open(source, *args, **kwargs)
    monkeypatch.setattr(owner.Image, "open", observe)
    assert controller.request_page_load(1)
    assert controller.request_page_load(2)
    assert jobs[0][1]() is None
    assert opened == []
    payload = jobs[1][1]()
    import os
    with app.project.images[2].open("rb") as target:
        info = os.fstat(target.fileno())
    assert opened == [(info.st_dev, info.st_ino)]
    jobs[1][2](payload)
    assert loaded[0][0] == 2
    payload["image"].close()
    payload["display_image"].close()


def test_rapid_navigation_serializes_decode_and_discards_superseded_pixels(tmp_path, monkeypatch):
    from threading import Event, Thread
    from PIL import Image
    from picture_capture.ui.controllers import page as owner
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    for page in app.project.images:
        Image.new("RGB", (24, 32), "white").save(page)
    entered, release, second_entered = Event(), Event(), Event()
    original = owner.normalize_page_rgb
    images, results = [], {}
    def slow_decode(opened):
        image = original(opened)
        images.append(image)
        if len(images) == 1:
            entered.set()
            assert release.wait(5)
        else:
            second_entered.set()
        return image
    monkeypatch.setattr(owner, "normalize_page_rgb", slow_decode)
    assert controller.request_page_load(1)
    first = Thread(target=lambda: results.update(first=jobs[0][1]()))
    first.start()
    try:
        assert entered.wait(5)
        assert controller.request_page_load(2)
        second = Thread(target=lambda: results.update(second=jobs[1][1]()))
        second.start()
        assert not second_entered.wait(0.05)
    finally:
        release.set()
        first.join(5)
    second.join(5)
    assert not first.is_alive() and not second.is_alive()
    assert results["first"] is None
    with pytest.raises(ValueError):
        images[0].getpixel((0, 0))
    assert results["second"]["index"] == 2
    results["second"]["image"].close()
    results["second"]["display_image"].close()



@pytest.mark.parametrize("key", ["page-load", "project-load"])
@pytest.mark.parametrize("delivery", ["stale", "adopted", "refused", "callback_error", "close_requested"])
def test_page_queue_releases_unadopted_pixels_even_when_payload_is_retained(delivery, key):
    import queue
    import traceback
    import tkinter as tk
    from PIL import Image
    from picture_capture.ui import background_job_runtime as runtime
    from picture_capture.ui.page_load_payload import PageLoadPayload

    source = Image.new("RGB", (32, 48), "white")
    display = source.resize((16, 24))
    existing = Image.new("RGB", (32, 48), "black")
    payload = PageLoadPayload(image=source, display_image=display)
    token = (key, 1)
    events = queue.Queue()
    result = payload if key == "page-load" else (object(), 0, payload, 1.0, "")
    events.put(("done", *token, result, None, None))
    calls = []
    app = SimpleNamespace(
        image=existing, _ui_worker_queue=events, _ui_worker_poll_job=None,
        _ui_worker_shutdown=False, _ui_close_requested=delivery == "close_requested",
        _ui_worker_active={token}, _ui_worker_close_wait=set(),
        _ui_worker_generations={key: 2 if delivery == "stale" else 1},
        after_idle=lambda *_: None, on_close=lambda: None,
        show_error=lambda *args: calls.append("error"),
    )

    def done(result):
        calls.append("done")
        if delivery in {"adopted", "callback_error"}:
            app.image = (result if key == "page-load" else result[2])["image"]
        if delivery == "callback_error":
            raise RuntimeError("synthetic callback failure")

    app._ui_worker_handlers = {token: (done, None)}
    runtime.poll_ui_worker_queue(app, deps={"tk": tk, "queue": queue, "traceback": traceback})
    assert not app._ui_worker_active and not app._ui_worker_handlers
    assert ("done" in calls) == (delivery not in {"stale", "close_requested"})
    with pytest.raises(ValueError):
        display.getpixel((0, 0))
    if delivery in {"adopted", "callback_error"}:
        assert app.image is source and source.getpixel((0, 0)) == (255, 255, 255)
    else:
        assert app.image is existing
        with pytest.raises(ValueError):
            source.getpixel((0, 0))
    assert existing.getpixel((0, 0)) == (0, 0, 0)
    source.close()
    existing.close()


def test_page_payload_alias_is_closed_once_unless_adopted(monkeypatch):
    from PIL import Image
    from picture_capture.ui.page_load_payload import PageLoadPayload
    image = Image.new("RGB", (16, 16))
    closed = []
    original = image.close
    monkeypatch.setattr(image, "close", lambda: (closed.append(True), original()))
    payload = PageLoadPayload(image=image, display_image=image)
    payload.release_unadopted(image)
    payload.release_unadopted()
    assert not closed
    discarded = PageLoadPayload(image=image, display_image=image)
    discarded.release_unadopted()
    discarded.release_unadopted()
    assert closed == [True]


@pytest.mark.parametrize("supersede_at", ["pdic", "ppp", "ocr"])
def test_superseded_page_worker_skips_remaining_sidecar_reads(tmp_path, monkeypatch, supersede_at):
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    for path in app.project.images:
        with Image.new("RGB", (24, 32), "white") as fixture:
            fixture.save(path)
    reads, images = [], []
    original = owner.normalize_page_rgb

    def normalize(opened):
        result = original(opened)
        images.append(result)
        return result

    def read(name):
        def action(*args):
            reads.append(name)
            if name == supersede_at:
                assert controller.request_page_load(2)
            return []
        return action

    def forbidden(*args):
        pytest.fail("obsolete page must not prepare a themed display")

    monkeypatch.setattr(owner, "normalize_page_rgb", normalize)
    monkeypatch.setattr(owner, "read_observed_pdic", read("pdic"))
    monkeypatch.setattr(owner, "read_observed_ppp", read("ppp"))
    monkeypatch.setattr(owner, "read_optional_page_ocr", lambda *_args, **_kwargs: read("ocr")())
    monkeypatch.setattr(owner, "themed_display_image", forbidden)
    assert controller.request_page_load(1)
    assert jobs[0][1]() is None
    expected = ["pdic", "ppp", "ocr"]
    assert reads == expected[:expected.index(supersede_at) + 1]
    assert len(images) == 1
    with pytest.raises(ValueError):
        images[0].getpixel((0, 0))
    assert app._pending_page_index == 2
    assert not loaded and not errors


@pytest.mark.parametrize("content,expected", [
    (None, {}), ("{bad", {}), ("[]", {}), ('{"columns":[]}', {"columns": []}),
])
def test_async_page_optional_ocr_cache_uses_direct_read(tmp_path, monkeypatch, content, expected):
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    page = app.project.images[1]
    with Image.new("RGB", (24, 32), "white") as fixture:
        fixture.save(page)
    folder = tmp_path / "ocr-cache"
    folder.mkdir()
    cache = folder / f"{page.stem}.json"
    if content is not None:
        cache.write_text(content, encoding="utf-8")
    monkeypatch.setattr(owner, "ocr_cache_root", lambda _: folder)
    original = Path.exists
    def exists(path, *args, **kwargs):
        if path == cache:
            pytest.fail("optional OCR cache must use direct read")
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "exists", exists)
    assert controller.request_page_load(1)
    payload = jobs[0][1]()
    try:
        assert payload["ocr_payload"] == expected
    finally:
        payload["image"].close()
        payload["display_image"].close()


@pytest.mark.parametrize("mode", ["light", "dark", "error"])
def test_shared_page_display_closes_intermediate_and_preserves_source(mode):
    from PIL import Image
    from picture_capture.ui.page_load_payload import prepare_page_display
    from picture_capture.ui.appearance import themed_display_image

    captured = []
    with Image.new("RGB", (80, 120), (245, 220, 190)) as source:
        original = source.tobytes()
        def theme(resized, appearance):
            captured.append(resized)
            if mode == "error":
                raise RuntimeError("theme failure")
            return themed_display_image(resized, appearance)

        def prepare():
            return prepare_page_display(source, (40, 60), mode, theme=theme,
                                        resampling=Image.Resampling.LANCZOS)
        if mode == "error":
            with pytest.raises(RuntimeError, match="theme failure"):
                prepare()
        else:
            display = prepare()
            try:
                with source.resize((40, 60), Image.Resampling.LANCZOS) as scaled:
                    expected = themed_display_image(scaled, mode)
                    try:
                        assert display.tobytes() == expected.tobytes()
                    finally:
                        if expected is not scaled:
                            expected.close()
                if mode == "light":
                    assert display is captured[0]
                    assert display.getpixel((0, 0)) == (245, 220, 190)
                else:
                    with pytest.raises(ValueError):
                        captured[0].getpixel((0, 0))
            finally:
                display.close()
        with pytest.raises(ValueError):
            captured[0].getpixel((0, 0))
        assert source.tobytes() == original


def test_shared_optional_ocr_reader_keeps_injected_json_loader(tmp_path):
    from picture_capture.ui.page_load_payload import read_optional_page_ocr
    cache = tmp_path / "ocr.json"
    cache.write_text("custom", encoding="utf-8")
    calls = []
    loader = SimpleNamespace(loads=lambda value: calls.append(value) or {"entries": []})
    assert read_optional_page_ocr(cache, json_module=loader) == {"entries": []}
    assert calls == ["custom"]
    cache.unlink()
    assert read_optional_page_ocr(cache, json_module=loader) == {}
    assert calls == ["custom"]


@pytest.mark.parametrize("reset,binary", [(True, False), (False, True), (True, True)])
def test_page_worker_omits_unusable_display_but_preserves_source(tmp_path, reset, binary):
    from PIL import Image

    controller, app, jobs, loaded, _, _ = _async_navigation_scene(tmp_path)
    app.view_scale = 0.4
    app.binary_preview_var = SimpleNamespace(get=lambda: binary)
    with Image.new("RGB", (140, 180), "white") as source:
        source.putpixel((20, 41), (32, 44, 56))
        source.save(app.project.images[1])
        pixels = source.tobytes()
    assert controller.request_page_load(1, reset_zoom=reset)
    # A toggle during decode must leave the canvas free to render the live mode.
    app.binary_preview_var.get = lambda: pytest.fail("worker touched Tk")
    _, worker, done, _ = jobs[-1]
    payload = worker()
    try:
        assert payload["display_image"] is None
        assert payload["image"].tobytes() == pixels
        done(payload)
        assert loaded[0][1]["preloaded"] is payload
    finally:
        payload.release_unadopted()


def test_async_worker_does_not_parse_unused_sections(tmp_path, monkeypatch):
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    controller, app, jobs, _loaded, _errors, _selections = _async_navigation_scene(tmp_path)
    target = app.project.images[1]
    with Image.new("RGB", (24, 32), "white") as fixture:
        fixture.save(target)
    calls = []
    monkeypatch.setattr(owner, "read_page_sections", lambda path: calls.append(path) or [], raising=False)
    assert controller.request_page_load(1)
    payload = jobs[0][1]()
    try:
        assert calls == []
        assert "page_sections" not in payload
        assert payload["page_load_source_stamp"] is not None
    finally:
        payload.release_unadopted()

@pytest.mark.parametrize("broken", [42, "bad", {"candidate_id": "bad"}, None])
def test_optional_ocr_reader_keeps_valid_metadata_when_candidate_collection_is_invalid(tmp_path, broken):
    import json
    from picture_capture.ui.page_load_payload import read_optional_page_ocr

    cache = tmp_path / "ocr.json"
    metadata = {"word": "alpha", "x": 10, "y": 20}
    cache.write_text(json.dumps({
        "review_candidates": broken, "final_entries": [None, metadata, 42],
    }), encoding="utf-8")
    result = read_optional_page_ocr(cache)
    assert result["review_candidates"] == []
    assert result["final_entries"] == [metadata]


@pytest.mark.parametrize("mode", ["1", "L", "LA", "RGB", "RGBA", "P"])
@pytest.mark.parametrize("appearance", ["light", "dark"])
def test_navigation_resizes_only_one_channel_for_proven_gray_source(tmp_path, monkeypatch, mode, appearance):
    import numpy as np
    from PIL import Image
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    from picture_capture.ui.appearance import themed_display_image

    controller, app, jobs, *_ = _async_navigation_scene(tmp_path)
    app.view_scale = 0.5
    app.appearance_mode = appearance
    source_path = app.project.images[1]
    with Image.fromarray(np.random.default_rng(573).integers(0, 256, (86, 94, 4), dtype=np.uint8)) as rgba:
        with rgba.convert(mode) as source:
            if mode == "P":
                source.info["transparency"] = 0
            source.save(source_path)
    with Image.open(source_path) as decoder, normalize_page_rgb(decoder) as expected_source:
        with expected_source.resize((47, 43), Image.Resampling.LANCZOS) as scaled:
            expected = themed_display_image(scaled, appearance)
            expected_pixels = expected.tobytes()
            expected_info = expected.info.copy()
            if expected is not scaled:
                expected.close()
        expected_source_pixels = expected_source.tobytes()
    original_resize = Image.Image.resize
    resized_modes = []

    def observe(image, *args, **kwargs):
        if image.size == (94, 86):
            resized_modes.append(image.mode)
        return original_resize(image, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "resize", observe)
    assert controller.request_page_load(1)
    payload = jobs[0][1]()
    try:
        assert payload["image"].tobytes() == expected_source_pixels
        assert payload["display_image"].tobytes() == expected_pixels
        assert payload["display_image"].info == expected_info
        assert resized_modes == (["L"] if mode in {"1", "L", "LA"} else ["RGB"])
    finally:
        payload.release_unadopted()


def test_grayscale_decoder_does_not_authorize_injected_color_normalizer(tmp_path, monkeypatch):
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    controller, app, jobs, *_ = _async_navigation_scene(tmp_path)
    app.view_scale = 0.5
    with Image.new("L", (94, 86), 150) as gray:
        gray.save(app.project.images[1])
    monkeypatch.setattr(owner, "normalize_page_rgb", lambda _: Image.new("RGB", (94, 86), (12, 80, 150)))
    assert controller.request_page_load(1)
    payload = jobs[0][1]()
    try:
        assert payload["display_image"].getpixel((0, 0)) == (12, 80, 150)
    finally:
        payload.release_unadopted()


def test_gray_display_releases_owned_bands_when_theme_fails(monkeypatch):
    from PIL import Image
    from picture_capture.ui.page_load_payload import prepare_page_display

    buffers = []
    original_getchannel, original_resize = Image.Image.getchannel, Image.Image.resize

    def getchannel(image, channel):
        result = original_getchannel(image, channel)
        buffers.append(result)
        return result

    def resize(image, *args, **kwargs):
        result = original_resize(image, *args, **kwargs)
        buffers.append(result)
        return result

    def fail_theme(resized, mode):
        buffers.append(resized)
        raise RuntimeError("theme failed")

    monkeypatch.setattr(Image.Image, "getchannel", getchannel)
    monkeypatch.setattr(Image.Image, "resize", resize)
    with Image.new("RGB", (94, 86), (73, 73, 73)) as source:
        with pytest.raises(RuntimeError, match="theme failed"):
            prepare_page_display(source, (31, 29), "dark", theme=fail_theme,
                                 resampling=Image.Resampling.LANCZOS, grayscale=True)
        assert len(buffers) == 3
        for buffer in buffers:
            with pytest.raises(ValueError, match="closed image"):
                buffer.getpixel((0, 0))
        assert source.getpixel((0, 0)) == (73, 73, 73)


def test_exact_rgb_startup_probe_matches_gray_pixels_and_rejects_hidden_color(monkeypatch):
    from PIL import Image
    from picture_capture.ui.page_load_payload import prepare_page_display

    size = (320, 340)
    original_resize = Image.Image.resize
    seen = []

    def observe(image, *args, **kwargs):
        if image.size == (3000, 3000):
            seen.append(image.mode)
        return original_resize(image, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "resize", observe)
    with Image.new("RGB", (3000, 3000), (127, 127, 127)) as source:
        with original_resize(source, size, Image.Resampling.LANCZOS) as expected:
            display = prepare_page_display(source, size, "light", theme=lambda image, _: image,
                resampling=Image.Resampling.LANCZOS, probe_gray_rgb=True)
            try:
                assert display.tobytes() == expected.tobytes()
                assert seen == ["L"]
            finally:
                display.close()
        seen.clear()
        # Intentionally outside the coarse sample coordinates. Even a
        # single colored pixel invalidates mono proof.
        source.putpixel((1111, 1113), (12, 180, 51))
        with original_resize(source, size, Image.Resampling.LANCZOS) as expected:
            display = prepare_page_display(source, size, "light", theme=lambda image, _: image,
                resampling=Image.Resampling.LANCZOS, probe_gray_rgb=True)
            try:
                assert display.tobytes() == expected.tobytes()
                assert seen == ["RGB"]
            finally:
                display.close()


def test_rgb_startup_probe_rejects_tint_without_expensive_full_histogram(monkeypatch):
    from PIL import Image
    from picture_capture.ui.page_load_payload import prepare_page_display

    size = (320, 340)
    monkeypatch.setattr(Image.Image, "getcolors", lambda *_: pytest.fail("tinted scan did not short circuit"))
    with Image.new("RGB", (3000, 3000), (127, 126, 125)) as source:
        with source.resize(size, Image.Resampling.LANCZOS) as expected:
            display = prepare_page_display(source, size, "light", theme=lambda image, _: image,
                resampling=Image.Resampling.LANCZOS, probe_gray_rgb=True)
            try:
                assert display.tobytes() == expected.tobytes()
            finally:
                display.close()


def test_rgb_probe_failure_falls_back_to_ordinary_display_and_navigation_skips_probe(monkeypatch):
    from PIL import Image
    from picture_capture.ui.page_load_payload import prepare_page_display

    calls = []

    def no_histogram(image, _limit):
        calls.append(image)
        raise MemoryError("synthetic unavailable optional proof")

    monkeypatch.setattr(Image.Image, "getcolors", no_histogram)
    size = (320, 340)
    with Image.new("RGB", (3000, 3000), (50, 50, 50)) as source:
        with source.resize(size, Image.Resampling.LANCZOS) as expected:
            for probe in (False, True):
                display = prepare_page_display(source, size, "light", theme=lambda image, _: image,
                    resampling=Image.Resampling.LANCZOS, probe_gray_rgb=probe)
                try:
                    assert display.tobytes() == expected.tobytes()
                    assert len(calls) == int(probe)
                finally:
                    display.close()


def test_async_page_worker_rejects_transient_symlink_target_replacement(tmp_path, monkeypatch):
    """Before/after path observations agree while a transient decoder sees B."""
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    page = app.project.images[1]
    a, b = tmp_path / "scan-a.png", tmp_path / "scan-b.png"
    Image.new("RGB", (12, 16), "white").save(a)
    Image.new("RGB", (12, 16), "black").save(b)
    try:
        page.symlink_to(a)
    except (NotImplementedError, OSError):
        pytest.skip("filesystem does not support creating symlinks")

    real_open = owner.Image.open
    original_stamp = page.stat()
    switched = False
    def transient_open(path, *args, **kwargs):
        nonlocal switched
        page.unlink()
        page.symlink_to(b)
        try:
            opened = real_open(path, *args, **kwargs)
            switched = True
            return opened
        finally:
            page.unlink()
            page.symlink_to(a)
    monkeypatch.setattr(owner.Image, "open", transient_open)
    assert controller.request_page_load(1)
    _, worker, done, failed = jobs[0]
    payload = worker()
    try:
        assert page.stat().st_ino == original_stamp.st_ino
        assert switched
        # With a bound decoder, pathname swaps at this seam cannot select B.
        assert payload["image"].getpixel((0, 0)) == (255, 255, 255)
        assert payload["page_load_source_stamp"] is not None
    finally:
        payload.release_unadopted()



def test_async_page_worker_rejects_target_retargeted_after_observation(tmp_path, monkeypatch):
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    page = app.project.images[1]
    a, b = tmp_path / "source-a.png", tmp_path / "source-b.png"
    Image.new("RGB", (12, 16), "white").save(a)
    Image.new("RGB", (12, 16), "black").save(b)
    try:
        page.symlink_to(a)
    except (NotImplementedError, OSError):
        pytest.skip("filesystem does not support creating symlinks")
    real_stamp, real_open = owner.page_load_source_stamp, owner.Image.open
    first_observation = True
    def after_observe(*args, **kwargs):
        nonlocal first_observation
        stamp = real_stamp(*args, **kwargs)
        if first_observation:
            first_observation = False
            page.unlink()
            page.symlink_to(b)
        return stamp
    def restore_at_decode(*args, **kwargs):
        opened = real_open(*args, **kwargs)
        page.unlink()
        page.symlink_to(a)
        return opened
    monkeypatch.setattr(owner, "page_load_source_stamp", after_observe)
    monkeypatch.setattr(owner.Image, "open", restore_at_decode)
    assert controller.request_page_load(1)
    _, worker, done, failed = jobs[0]
    try:
        with pytest.raises(OSError, match="源图"):
            result = worker()
            if result is not None:
                result.release_unadopted()
    finally:
        if page.resolve() != a:
            page.unlink()
            page.symlink_to(a)
    failed(OSError("源图变化"), "")
    assert not loaded and errors and selections == [0]
    assert app._pending_page_index is None


@pytest.mark.parametrize("kind", ["pdic", "ppp"])
def test_async_page_worker_refuses_transient_primary_route_before_adoption(tmp_path, monkeypatch, kind):
    """A successful stat before/after cannot authorize a different opened PDIC."""
    from PIL import Image
    from picture_capture.ui.controllers import page as owner

    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    page = app.project.images[1]
    with Image.new("RGB", (12, 16), "white") as image:
        image.save(page)
    pdic = owner.pdic_path(page) if kind == "pdic" else owner.ppp_read_path_for_image(page)
    pdic.parent.mkdir(parents=True, exist_ok=True)
    a, b = tmp_path / "source-a.data", tmp_path / "source-b.data"
    if kind == "pdic":
        a.write_text("原詞#3#4#25#25#001#@#@\n", encoding="utf-8")
        b.write_text("另一詞#5#6#42#38#001#@#@\n", encoding="utf-8")
    else:
        a.write_text("1\tA\t|1,2|3,4|5,6\n", encoding="utf-8")
        b.write_text("1\tB\t|4,5|6,7|8,9\n", encoding="utf-8")
    linked = True
    try:
        pdic.symlink_to(a)
    except (OSError, NotImplementedError):
        # Windows may forbid symlink creation; still supply a real, distinct
        # file handle at the same data-read seam without changing the path.
        linked = False
        pdic.write_bytes(a.read_bytes())
    before = pdic.stat()
    original = Path.open
    opened_other = []
    def retarget(path, *args, **kwargs):
        import sys
        if path != pdic or sys._getframe(1).f_code.co_name in {
            "page_load_source_stamp", "_prefetch_section_content_digest",
        }:
            return original(path, *args, **kwargs)
        if not linked:
            opened_other.append(True)
            return original(b, *args, **kwargs)
        pdic.unlink()
        pdic.symlink_to(b)
        try:
            stream = original(path, *args, **kwargs)
            opened_other.append(True)
            return stream
        finally:
            pdic.unlink()
            pdic.symlink_to(a)
    monkeypatch.setattr(Path, "open", retarget)
    assert controller.request_page_load(1)
    _, worker, _, failed = jobs[0]
    try:
        payload = worker()
    except OSError as error:
        failed(error, "")
        assert opened_other and not loaded and errors and selections == [0]
        assert app._pending_page_index is None
    else:
        try:
            assert False, (
                "worker must reject a primary handle unlike its observation, not accept "
                + repr((payload["entries"], payload["polygons"]))
            )
        finally:
            payload.release_unadopted()
    assert pdic.stat().st_ino == before.st_ino and (not linked or pdic.resolve() == a)


def test_observed_pdic_retains_manual_classification_and_normal_missing_sidecar(tmp_path):
    import json
    from PIL import Image
    from picture_capture.io.formats import pdic_path
    from picture_capture.persistence.project_storage import ppp_read_path_for_image, ocr_cache_root
    from picture_capture.proofreading.classification import (
        SIDECAR_FORMAT, classification_sidecar_path, get_entry_classification,
    )
    from picture_capture.ui.page_load_freshness import PageSourceChanged, page_load_source_stamp
    from picture_capture.ui.page_load_payload import read_observed_pdic

    page = tmp_path / "001.png"
    with Image.new("RGB", (12, 16), "white") as image:
        image.save(page)
    pdic = pdic_path(page)
    observe = lambda: page_load_source_stamp(
        page, tmp_path, pdic_path=pdic_path, ppp_read_path=ppp_read_path_for_image, ocr_root=ocr_cache_root,
    )
    missing = observe()
    assert read_observed_pdic(pdic, missing) == []
    pdic.parent.mkdir(parents=True, exist_ok=True)
    # Legacy encoding and supplementary Han are decoded by the canonical parser.
    pdic.write_bytes("啁�𠯩#3#4#25#25#001#@#@\n".encode("utf-16"))
    with pytest.raises(PageSourceChanged):
        read_observed_pdic(pdic, missing)
    sidecar = classification_sidecar_path(pdic)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(json.dumps({"format": SIDECAR_FORMAT, "entries": [{
        "word": "啁�𠯩", "x": 3, "y": 4, "entry_scale": "oversized",
        "entry_source": "manual", "manual_override": True, "detected_head_height": 27,
    }]}), encoding="utf-8")
    seen = observe()
    [entry] = read_observed_pdic(pdic, seen)
    assert (entry.word, entry.x, entry.y) == ("啁�𠯩", 3, 4)
    meta = get_entry_classification(entry)
    assert meta.manual_override and meta.entry_scale == "oversized" and meta.detected_head_height == 27
    pdic.unlink()
    with pytest.raises(PageSourceChanged):
        read_observed_pdic(pdic, seen)



@pytest.mark.parametrize("case", ["ordinary", "filtered", "closed", "absent", "colored", "force"])
def test_navigation_seed_only_for_live_ordinary_gray_review(tmp_path, case):
    from hashlib import sha256
    from PIL import Image
    from picture_capture.ui.startup_review_seed import install_startup_review_seed, current_startup_review_seed
    from picture_capture.preprocess.page_pixels import normalize_page_rgb

    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    target = app.project.images[1]
    with Image.new("RGB" if case == "colored" else "L", (64, 96),
                   "red" if case == "colored" else 87) as scan:
        scan.save(target)
    if case != "absent":
        app.review_window = SimpleNamespace(winfo_exists=lambda: case != "closed",
            _filter_rows_active=case == "filtered")
    app.after = lambda *args: None
    assert controller.request_page_load(1, force=case == "force")
    _, work, done, _ = jobs[0]
    payload = work()
    seed = payload.get("startup_review_seed")
    assert bool(seed) == (case == "ordinary")
    done(payload)
    try:
        assert loaded[0][1]["preloaded"] is payload
        if seed is not None:
            app.image = payload["image"]
            install_startup_review_seed(app, payload, app.image, target)
            assert current_startup_review_seed(app, target, app.image, Image.open, normalize_page_rgb) is seed
            pixels, gray = seed.take(target, sha256(target.read_bytes()).digest(), compact=True)
            with pixels:
                assert gray and pixels.mode == "L"
                with pixels.convert("RGB") as rgb:
                    assert rgb.tobytes() == app.image.tobytes()
            assert seed.take(target, seed.digest) is None
    finally:
        payload.release_unadopted()


def test_superseded_navigation_releases_private_review_seed(tmp_path):
    from PIL import Image
    controller, app, jobs, loaded, errors, selections = _async_navigation_scene(tmp_path)
    with Image.new("L", (64, 96), 87) as scan:
        scan.save(app.project.images[1])
    app.review_window = SimpleNamespace(winfo_exists=lambda: True)
    assert controller.request_page_load(1)
    _, work, done, _ = jobs[0]
    payload = work()
    seed = payload["startup_review_seed"]
    plane = seed.private_display_plane()
    assert plane is not None
    assert controller.request_page_load(2)
    done(payload)
    assert not loaded
    with pytest.raises(ValueError, match="closed"):
        plane.getpixel((0, 0))
    with pytest.raises(ValueError, match="closed"):
        payload["image"].getpixel((0, 0))
