"""Round 73: physical batch OCR UI flow, no lost editor or worker callbacks."""
from __future__ import annotations

from types import SimpleNamespace

from picture_capture.models import AppSettings
from picture_capture.ui.batch_ocr_flow import run_existing_pdic_batch


class Variable:
    def __init__(self, value=""):
        self.value = value

    def set(self, value):
        self.value = value


class FakeApp:
    def __init__(self, root):
        self.project = SimpleNamespace(
            root=root,
            images=[root / "first.png", root / "second.png"],
        )
        self.settings = AppSettings()
        self._batch_active = False
        self._batch_foreground_pages = False
        self.current_index = 0
        self.status_var = Variable()
        self.events = []
        self.batch = None

    def _guard_transformed_geometry(self, title):
        self.events.append(("geometry", title))
        return True

    def _sync_entry_editor_texts(self):
        self.events.append(("sync-editor",))

    def save_pdic(self, *, silent, sync_editors):
        self.events.append(("save-pdic", silent, sync_editors))

    def pages_tuple(self, index):
        return (str(index), "@", "@")

    def _start_batch_task(self, title, indices, worker, done, **kwargs):
        self.events.append(("schedule", title, list(indices), kwargs))
        self.batch = (worker, done)

    def load_page(self, index, *, skip_current_save):
        self.events.append(("load-page", index, skip_current_save))


def make_deps(app, *, consent=True, eligible=True):
    calls = []

    def askyesno(title, text, *, parent):
        calls.append(("prompt", title, parent))
        assert "已有 PDIC" in text
        return consent

    def process(page, index, root, settings, rules, pages, *, deps):
        calls.append(("page", page.name, index, pages, rules))
        assert page == app.project.images[index]
        assert root == app.project.root
        assert settings is not app.settings
        assert "ocr_entries" in deps and "write_pdic" in deps
        return 2

    live = {
        "read_pdic": lambda path: ["marker"] if eligible and path.stem == "first" else [],
        "pdic_path": lambda page: page.with_suffix(".PDIC"),
        "messagebox": SimpleNamespace(askyesno=askyesno),
        "load_replace_rules": lambda path: ("rules", path.name),
        "replace_rules_path": lambda root: root / "replace.json",
        "process_existing_pdic_page": process,
    }
    for key in (
        "Image", "normalize_page_rgb", "effective_page_settings",
        "page_template_analysis_image", "read_page_sections",
        "sort_entries_reading_order", "derive_geometry", "ocr_entries",
        "qt_root", "export_ocred", "write_pdic",
    ):
        live[key] = object()
    return (lambda: live), calls, live


def test_batch_selection_prompts_flushes_editor_and_schedules_first_pdic(tmp_path):
    app = FakeApp(tmp_path)
    deps, calls, live = make_deps(app)
    run_existing_pdic_batch(app, dependencies=deps)
    assert calls == [("prompt", "批量 OCR", app)]
    assert app.events[:2] == [
        ("geometry", "批量 OCR"),
        ("save-pdic", True, True),
    ]
    item = app.events[2]
    assert item[0:3] == ("schedule", "批量 OCR", [0])
    assert item[3]["foreground_page_edit"] is True
    assert item[3]["allow_pdic_edits"] is True
    assert item[3]["item_label"](0) == "first.png"

    # Preserve original controller global-patching behavior: the worker must
    # resolve dependent operations at execution time, not at scheduling time.
    replacement_calls = []
    original = live["process_existing_pdic_page"]
    live["process_existing_pdic_page"] = (
        lambda *args, **kwargs: replacement_calls.append(args[0].name) or original(
            *args, **kwargs
        )
    )
    worker, done = app.batch
    assert worker(0, 1, 1) == 2
    assert replacement_calls == ["first.png"]
    assert calls[-1] == (
        "page", "first.png", 0, ("0", "@", "@"), ("rules", "replace.json"),
    )

    done(1, 1, False, [2], None)
    assert ("load-page", 0, True) in app.events
    assert app.status_var.value == "批量 OCR 完成：2 个词条"


def test_foreground_batch_stopping_does_not_reload_editable_page(tmp_path):
    app = FakeApp(tmp_path)
    app._batch_foreground_pages = True
    dependencies, _, _ = make_deps(app)
    run_existing_pdic_batch(app, dependencies=dependencies)
    _, done = app.batch
    done(1, 2, True, [2], None)
    assert not any(e[0] == "load-page" for e in app.events)
    assert app.status_var.value == "批量 OCR 已停止：完成 1/2 页，共 2 个词条"


def test_batch_completion_error_does_not_reload_or_change_status(tmp_path):
    app = FakeApp(tmp_path)
    dependencies, _, _ = make_deps(app)
    run_existing_pdic_batch(app, dependencies=dependencies)
    _, done = app.batch
    done(0, 1, False, [], RuntimeError("injected"))
    assert not any(e[0] == "load-page" for e in app.events)
    assert app.status_var.value == ""


def test_cancel_confirmation_keeps_editor_untouched(tmp_path):
    app = FakeApp(tmp_path)
    dependencies, calls, _ = make_deps(app, consent=False)
    run_existing_pdic_batch(app, dependencies=dependencies)
    assert calls == [("prompt", "批量 OCR", app)]
    assert app.events == [("geometry", "批量 OCR")]
    assert app.batch is None


def test_no_existing_pdic_does_not_prompt_or_schedule(tmp_path):
    app = FakeApp(tmp_path)
    dependencies, calls, _ = make_deps(app, eligible=False)
    run_existing_pdic_batch(app, dependencies=dependencies)
    assert calls == []
    assert app.batch is None
    assert app.status_var.value == "没有含 PDIC 词条的页面可执行批量 OCR"


def test_busy_batch_never_inspects_other_page_markers(tmp_path):
    app = FakeApp(tmp_path)
    app._batch_active = True
    dependencies, calls, _ = make_deps(app)
    run_existing_pdic_batch(app, dependencies=dependencies)
    assert calls == []
    assert app.events == []
    assert app.batch is None


def test_batch_ocr_preflight_save_failure_cannot_dispatch(tmp_path):
    app = FakeApp(tmp_path)
    deps, _, _ = make_deps(app)
    def failed_save(**kwargs):
        assert kwargs == {"silent": True, "sync_editors": True}
        raise OSError("review save refused")
    app.save_pdic = failed_save
    run_existing_pdic_batch(app, dependencies=deps)
    assert app.batch is None
    assert "已取消" in app.status_var.value
    assert ("sync-editor",) not in app.events


def test_batch_ocr_rechecks_navigation_after_confirmation(tmp_path):
    app = FakeApp(tmp_path)
    deps, _, live = make_deps(app)
    def consent(*args, **kwargs):
        app.current_index = 1
        return True
    live["messagebox"].askyesno = consent
    run_existing_pdic_batch(app, dependencies=deps)
    assert app.batch is None
    assert app.events == [("geometry", "批量 OCR")]


def test_batch_ocr_rechecks_saved_marker_eligibility(tmp_path):
    app = FakeApp(tmp_path)
    deps, _, live = make_deps(app)
    def saved(**kwargs):
        live["read_pdic"] = lambda path: []
    app.save_pdic = saved
    run_existing_pdic_batch(app, dependencies=deps)
    assert app.batch is None
    assert app.status_var.value == "没有含 PDIC 词条的页面可执行批量 OCR"


def test_batch_ocr_legacy_inventory_is_scoped_around_each_read_pass(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from picture_capture.ui import batch_ocr_flow
    app = FakeApp(tmp_path)
    deps, _, live = make_deps(app)
    inventories = []
    active = []
    original_read = live["read_pdic"]
    original_prompt = live["messagebox"].askyesno

    @contextmanager
    def scope(cache):
        assert not active
        inventories.append(cache)
        active.append(cache)
        try:
            yield
        finally:
            active.pop()

    def read(path):
        assert active
        return original_read(path)

    def prompt(*args, **kwargs):
        assert not active
        return original_prompt(*args, **kwargs)

    monkeypatch.setattr(batch_ocr_flow, "casefold_lookup_scope", scope)
    live["read_pdic"] = read
    live["messagebox"].askyesno = prompt
    run_existing_pdic_batch(app, dependencies=deps)
    assert app.batch is not None
    assert len(inventories) == 2 and inventories[0] is not inventories[1]
    assert not active


def test_batch_ocr_includes_new_current_markers_after_confirmed_save(tmp_path):
    app = FakeApp(tmp_path)
    app.entries = [object()]
    deps, calls, live = make_deps(app, eligible=False)
    def save(**kwargs):
        live["read_pdic"] = lambda path: ["saved"] if path.stem == "first" else []
    app.save_pdic = save
    run_existing_pdic_batch(app, dependencies=deps)
    assert app.batch is not None
    assert calls[0][0] == "prompt"
    assert app.events[-1][2] == [0]


def test_batch_ocr_refuses_recovery_before_reading_sidecars(tmp_path):
    app = FakeApp(tmp_path)
    app._batch_reload_required_page = app.project.images[0]
    def forbidden():
        raise AssertionError("must not inspect any sidecars during recovery")
    run_existing_pdic_batch(app, dependencies=forbidden)
    assert app.batch is None


def test_batch_ocr_refuses_same_project_image_reorder_during_prompt(tmp_path):
    app = FakeApp(tmp_path)
    deps, _, live = make_deps(app)
    def consent(*args, **kwargs):
        app.project.images.reverse()
        return True
    live["messagebox"].askyesno = consent
    run_existing_pdic_batch(app, dependencies=deps)
    assert app.batch is None
    assert app.events == [("geometry", "批量 OCR")]


def test_batch_worker_uses_confirmed_image_paths_not_mutable_project_list(tmp_path):
    app = FakeApp(tmp_path)
    deps, _, live = make_deps(app)
    run_existing_pdic_batch(app, dependencies=deps)
    worker, _ = app.batch
    original = app.project.images[0]
    app.project.images.reverse()
    captured = []
    live["process_existing_pdic_page"] = lambda page, *args, **kwargs: captured.append(page) or 1
    assert worker(0, 1, 1) == 1
    assert captured == [original]


def test_real_batch_inventory_uses_validated_count_without_entry_objects(tmp_path, monkeypatch):
    from picture_capture.io import formats

    app = FakeApp(tmp_path)
    deps, _, live = make_deps(app)
    live["read_pdic"] = formats.read_pdic
    app.project.images[0].with_suffix(".PDIC").write_text("word#1#2", encoding="utf-8")
    monkeypatch.setattr(formats, "Entry", lambda **kw: (_ for _ in ()).throw(
        AssertionError("preflight allocated an Entry")))
    run_existing_pdic_batch(app, dependencies=deps)
    assert app.batch is not None
    assert app.events[-1][2] == [0]


def test_real_batch_inventory_rejects_late_invalid_record_before_confirmation(tmp_path):
    import pytest
    from picture_capture.io import formats

    app = FakeApp(tmp_path)
    deps, calls, live = make_deps(app)
    live["read_pdic"] = formats.read_pdic
    app.project.images[0].with_suffix(".PDIC").write_text("word#1#2\ninvalid", encoding="utf-8")
    with pytest.raises(ValueError, match="第 2 行"):
        run_existing_pdic_batch(app, dependencies=deps)
    assert not calls and app.batch is None


def test_opt_in_cpu_batch_uses_existing_foreground_parallel_coordinator(tmp_path, monkeypatch):
    from picture_capture.ocr import batch_cpu_pool
    app = FakeApp(tmp_path)
    app.settings.ocr_engine = "tesseract"
    deps, _, live = make_deps(app)
    live["read_pdic"] = lambda _: ["marker"]
    routes = {i: (p, p.with_suffix(".pdic"), tmp_path / "QT" / f"{p.stem}.OCRed")
              for i, p in enumerate(app.project.images)}
    monkeypatch.setattr(batch_cpu_pool, "plan_cpu_batch",
                        lambda images, indices, root, settings, providers: routes)
    from picture_capture.runtime import resource_budget
    monkeypatch.setattr(resource_budget, "tesseract_batch_workers", lambda count: 2)
    captured = {}
    def parallel(title, indices, worker, builder, **kwargs):
        captured.update(title=title, indices=list(indices), worker=worker, builder=builder, kwargs=kwargs)
        return True
    app._start_parallel_batch_task = parallel
    assert run_existing_pdic_batch(app, dependencies=deps) is True
    assert app.batch is None  # no second serial task
    assert captured["indices"] == [0, 1]
    assert captured["worker"] is batch_cpu_pool.cpu_batch_ocr_page_job
    assert captured["kwargs"]["max_workers"] == 2
    assert captured["kwargs"]["foreground_page_edit"] is True
    assert captured["kwargs"]["allow_pdic_edits"] is True
    assert captured["kwargs"]["respect_cpu_workers"] is True
    assert captured["kwargs"]["isolate_worker"] is True
    app.project.images.reverse()
    args = captured["builder"](0, 1, 2)
    assert args[0] == routes[0]
    assert args[1] == 0 and args[2] == tmp_path
    assert args[3] is not app.settings
    assert args[-1] == ("0", "@", "@")
