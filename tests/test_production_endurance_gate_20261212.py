"""Endurance gate must reject insufficient evidence and persistent growth."""
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
memory_report = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))["_endurance_memory_report"]
MIB = 1024**2


def test_endurance_rejects_short_session():
    with pytest.raises(RuntimeError, match="eight"):
        memory_report([300 * MIB] * 7)


def test_endurance_ignores_initial_allocator_warmup():
    data = [100, 180, 300, 305, 301, 309, 305, 302]
    report = memory_report([value * MIB for value in data])
    assert report["baseline_rss_bytes"] == 301 * MIB
    assert report["tail_rss_bytes"] == 305 * MIB


def test_endurance_fails_persistent_growth():
    data = [100, 200, 300, 300, 300, 500, 510, 520]
    with pytest.raises(RuntimeError, match="sustained RSS growth"):
        memory_report([value * MIB for value in data])


@pytest.mark.parametrize("invalid", [0, -1, None, 300.5])
def test_endurance_rejects_invalid_rss_measurement(invalid):
    data = [300 * MIB] * 8
    data[4] = invalid
    with pytest.raises(RuntimeError, match="RSS measurements"):
        memory_report(data)



def test_short_memory_diagnostic_is_separate_from_endurance_gate():
    import inspect

    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    diagnostic = inspect.getsource(smoke["_exercise_high_resolution_diagnostic"])
    endurance = inspect.getsource(smoke["_exercise_production_endurance"])
    assert "_exercise_high_resolution(" in diagnostic
    assert "_endurance_phase_sample(" in diagnostic
    settle = inspect.getsource(smoke["_settle_control_project"])
    assert "_settle_control_project(" in diagnostic
    assert "_settle_control_project(" in endurance
    assert "app._load_project(root)" in settle
    assert "read_pdic(pdic_path(pages[0]))" in settle
    assert "sha256(page.read_bytes())" in settle
    assert "app.review_window is None" in settle
    assert "_endurance_memory_report(" not in diagnostic
    assert "_endurance_memory_report(" in endurance
    assert "minutes * 60" in endurance
    workflow = (ROOT / ".github/workflows/production-endurance.yml").read_text()
    assert "--endurance-minutes 120" in workflow
    assert "--high-resolution-cycles" not in workflow



def test_mixed_diagnostic_cannot_be_confused_with_formal_acceptance():
    import inspect

    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    source = inspect.getsource(smoke["_exercise_production_endurance"])
    assert '"diagnostic_only": True' in source
    assert "len(cycles) < diagnostic_cycles if diagnostic_cycles else" in source
    assert source.index("if diagnostic_cycles:") < source.index("_endurance_memory_report(")
    workflow = (ROOT / ".github/workflows/production-endurance.yml").read_text()
    assert "--endurance-minutes 120" in workflow
    assert "--mixed-diagnostic-cycles" not in workflow



def test_image_owner_hints_record_shape_and_fields_without_content():
    from PIL import Image

    summarize = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))["_large_image_owner_summary"]
    image = Image.new("RGB", (800, 600))
    owner = {"private_source": image, "word": "NEVER_INCLUDE_THIS_TEXT"}
    try:
        summary = summarize(image, [image])
        assert summary["size"] == [800, 600] and summary["mode"] == "RGB"
        assert any(hint.get("kind") == "dict" and "private_source" in hint.get("fields", ())
                   for hint in summary["owners"])
        assert "NEVER_INCLUDE_THIS_TEXT" not in repr(summary)
        assert owner["private_source"] is image
    finally:
        image.close()



def test_native_allocator_parser_uses_aggregate_totals_without_double_counting():
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    parse = smoke["_parse_native_malloc_info"]
    xml = b"""<malloc version="1">
      <heap nr="0"><total type="rest" size="100"/><system type="current" size="1000"/></heap>
      <heap nr="1"><total type="rest" size="200"/><system type="current" size="2000"/></heap>
      <total type="fast" size="50"/><total type="rest" size="300"/>
      <total type="mmap" size="4000"/><system type="current" size="3000"/>
    </malloc>"""
    assert parse(xml) == {
        "native_malloc_arena_count": 2,
        "native_malloc_arena_bytes": 3000,
        "native_malloc_free_bytes": 350,
        "native_malloc_mmap_bytes": 4000,
        "native_malloc_nonfree_estimate_bytes": 6650,
    }


def test_native_allocator_probe_is_optional_and_nonnegative():
    import os
    import sys
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    for _ in range(3):
        result = smoke["_native_malloc_snapshot"]()
        if not sys.platform.startswith("linux"):
            assert result == {}
            continue
        assert result["native_malloc_status"] in {"ok", "unavailable"}
        if os.confstr_names.get("CS_GNU_LIBC_VERSION") is not None:
            if os.confstr("CS_GNU_LIBC_VERSION"):
                assert result["native_malloc_status"] == "ok", result
        if result["native_malloc_status"] == "ok":
            assert result["native_malloc_method"] in {"malloc_info", "mallinfo2"}
            assert result["native_malloc_arena_bytes"] > 0
            assert all(value >= 0 for value in result.values() if type(value) is int)
            if result["native_malloc_method"] == "malloc_info":
                assert result["native_malloc_arena_count"] >= 1
        else:
            assert "native_malloc_error" in result



def test_native_allocator_fallback_reports_method_and_does_not_invent_arena_count(monkeypatch):
    import ctypes
    import sys
    if not sys.platform.startswith("linux"):
        pytest.skip("glibc diagnostic only")
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    probe = smoke["_native_malloc_snapshot"]
    original = ctypes.CDLL
    def fail_xml(libc):
        raise ValueError("synthetic XML failure")
    monkeypatch.setitem(probe.__globals__, "_native_malloc_xml_snapshot", fail_xml)
    try:
        getattr(original("libc.so.6"), "mallinfo2")
    except (OSError, AttributeError):
        pytest.skip("mallinfo2 not available")
    result = probe()
    assert result["native_malloc_status"] == "ok"
    assert result["native_malloc_method"] == "mallinfo2"
    assert result["native_malloc_xml_error"] == "ValueError"
    assert result["native_malloc_xml_error_detail"] == "synthetic XML failure"
    assert result["native_malloc_arena_bytes"] > 0
    assert "native_malloc_arena_count" not in result


def test_native_allocator_unavailable_is_not_silent(monkeypatch):
    import ctypes
    import sys
    if not sys.platform.startswith("linux"):
        pytest.skip("glibc diagnostic only")
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    def missing(*args, **kwargs):
        raise OSError("synthetic missing libc")
    monkeypatch.setattr(ctypes, "CDLL", missing)
    assert smoke["_native_malloc_snapshot"]() == {
        "native_malloc_status": "unavailable", "native_malloc_error": "libc",
    }


def test_native_ocr_speed_summary_requires_equal_workloads_and_byte_parity():
    compare = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))["_native_ocr_comparison"]
    serial = {"pages": 16, "exact_texts": 32, "source_hashes": ["a"],
              "sidecar_hashes": ["b"], "seconds": 4.0}
    parallel = dict(serial, seconds=2.5)
    result = compare(serial, parallel)
    assert result["speedup"] == 1.6
    assert result["wall_time_reduction_percent"] == 37.5
    assert "excludes child" in result["memory_scope"]
    for update in ({"pages": 15}, {"exact_texts": 31}, {"source_hashes": ["c"]},
                   {"sidecar_hashes": ["c"]}, {"seconds": 0}, {"seconds": float("nan")}):
        with pytest.raises(RuntimeError):
            compare(serial, dict(parallel, **update))
    assert compare(serial, dict(parallel, seconds=5.0))["speedup"] == 0.8


def test_high_resolution_diagnostics_separate_fixture_open_and_navigation():
    import inspect
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    source = inspect.getsource(smoke["_exercise_high_resolution"])
    markers = ["high-resolution-fixtures", "high-resolution-open",
               "high-resolution-sequential", "high-resolution-navigation"]
    assert [source.index('"' + name + '"') for name in markers] == sorted(
        source.index('"' + name + '"') for name in markers)
    probe = inspect.getsource(smoke["_endurance_phase_sample"])
    for name in markers:
        assert '"' + name + '"' in probe
    assert "gc.collect(" not in probe and "malloc_trim(" not in probe


@pytest.mark.parametrize("label", ["diagnostic", "endurance"])
def test_shared_control_settle_preserves_disk_and_live_checks(tmp_path, monkeypatch, label):
    import hashlib
    from types import SimpleNamespace
    from picture_capture.io import formats
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    settle = smoke["_settle_control_project"]
    page = tmp_path / "scan.png"
    page.write_bytes(b"synthetic scan")
    hashes = [hashlib.sha256(page.read_bytes()).hexdigest()]
    expected = SimpleNamespace(word="edited-installed-wheel")
    monkeypatch.setattr(formats, "pdic_path", lambda path: path.with_suffix(".PDIC"))
    monkeypatch.setattr(formats, "read_pdic", lambda path: [expected])
    calls = []
    app = SimpleNamespace(current_page=None, image=object(), entries=[expected],
                          _page_meta_job=None, _batch_active=False,
                          _batch_finishing=False, _batch_reload_required_page=None,
                          review_window=None, _ui_worker_key_active=lambda key: False)
    def load(root):
        calls.append(root)
        app.current_page = page
    app._load_project = load
    def pump(predicate, description):
        assert predicate(), description
        calls.append(description)
    settle(app, pump, tmp_path, [page], hashes, label=label)
    assert calls == [tmp_path, f"{label} return to control project",
                     f"{label} settled control project"]
    page.write_bytes(b"changed")
    with pytest.raises(AssertionError):
        settle(app, pump, tmp_path, [page], hashes, label=label)


def test_short_diagnostics_compare_both_workloads_without_changing_endurance():
    import re
    # CI's core test environment intentionally does not install PyYAML.
    # Assert the checked-in workflow contract without an optional dependency.
    workflow = (ROOT / ".github/workflows/navigation-memory-diagnostic.yml").read_text()
    assert set(re.findall(r"^\s+argument: (--[a-z-]+)$", workflow, re.MULTILINE)) == {
        "--high-resolution-cycles", "--mixed-diagnostic-cycles",
    }
    assert re.search(r"^\s+fail-fast: false$", workflow, re.MULTILINE)
    assert '"$DIAGNOSTIC_ARGUMENT" 8' in workflow
    assert "--endurance-minutes" not in workflow
    gate = (ROOT / ".github/workflows/production-endurance.yml").read_text()
    assert "--endurance-minutes 120" in gate


def test_native_batch_diagnostic_distinguishes_fixtures_open_inference_and_reopen():
    import inspect
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    source = inspect.getsource(smoke["_exercise_batch_native_ocr"])
    phases = ["batch-ocr-fixtures", "batch-ocr-open",
              "batch-ocr-completed", "batch-ocr-reopened"]
    positions = [source.index('"' + phase + '"') for phase in phases]
    assert positions == sorted(positions)
    probe = inspect.getsource(smoke["_endurance_phase_sample"])
    assert all('"' + phase + '"' in probe for phase in phases)
    assert 'cycle_id=cycle_id' in inspect.getsource(smoke["_exercise_production_endurance"])


def test_large_project_diagnostic_separates_traversal_and_review_lifetime():
    import inspect
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    source = inspect.getsource(smoke["_exercise_large_project"])
    phases = ["large-fixtures", "large-open", "large-traversal",
              "large-before-review", "large-review-open",
              "large-review-navigated", "large-review-closed",
              "large-before-batch-crop"]
    positions = [source.index('"' + phase + '"') for phase in phases]
    assert positions == sorted(positions)
    probe = inspect.getsource(smoke["_endurance_phase_sample"])
    assert all('"' + phase + '"' in probe for phase in phases)


def test_fixture_drawing_context_released_before_save_even_on_failure():
    import ast
    import inspect

    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    for name in ("_exercise_large_project", "_exercise_batch_native_ocr"):
        tree = ast.parse(inspect.getsource(smoke[name]))
        handlers = [node for node in ast.walk(tree) if isinstance(node, ast.Try)
                    and any(isinstance(stmt, ast.Delete)
                            and any(isinstance(target, ast.Name) and target.id == "draw"
                                    for target in stmt.targets)
                            for stmt in node.finalbody)]
        assert len(handlers) == 1
        assert any(isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Attribute)
                   and isinstance(node.func.value, ast.Name)
                   and node.func.value.id == "draw"
                   for node in ast.walk(handlers[0]))
        saves = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute) and node.func.attr == "save"
                 and isinstance(node.func.value, ast.Name) and node.func.value.id == "image"]
        assert saves and handlers[0].end_lineno < min(saves)


def test_allocator_schema_failure_identifies_missing_total():
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    xml = b'<malloc><system type="current" size="1000"/></malloc>'
    with pytest.raises(ValueError, match="missing allocator total: total/rest"):
        smoke["_parse_native_malloc_info"](xml)


def test_native_allocator_parser_accepts_fastbin_free_glibc_schema():
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    xml = b"""<malloc version="1">
      <heap nr="0"><total type="rest" size="100"/></heap>
      <heap nr="1"><total type="rest" size="200"/></heap>
      <total type="rest" size="300"/>
      <total type="mmap" size="4000"/><system type="current" size="3000"/>
    </malloc>"""
    assert smoke["_parse_native_malloc_info"](xml) == {
        "native_malloc_arena_count": 2,
        "native_malloc_arena_bytes": 3000,
        "native_malloc_free_bytes": 300,
        "native_malloc_mmap_bytes": 4000,
        "native_malloc_nonfree_estimate_bytes": 6700,
    }


def test_native_allocator_parser_rejects_missing_legacy_fast_aggregate():
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    xml = b"""<malloc>
      <heap nr="0"><total type="fast" size="50"/></heap>
      <system type="current" size="1000"/>
      <total type="rest" size="100"/><total type="mmap" size="0"/>
    </malloc>"""
    with pytest.raises(ValueError, match="missing allocator total: total/fast"):
        smoke["_parse_native_malloc_info"](xml)


@pytest.mark.parametrize("xml, missing", [
    (b'<malloc/>', "system/current"),
    (b'<malloc><system type="current" size="1000"/>'
     b'<total type="rest" size="100"/></malloc>', "total/mmap"),
])
def test_native_allocator_parser_still_requires_other_aggregates(xml, missing):
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    with pytest.raises(ValueError, match=f"missing allocator total: {missing}"):
        smoke["_parse_native_malloc_info"](xml)


def test_navigation_method_probe_preserves_results_and_restores_methods():
    from types import SimpleNamespace
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    diagnose = smoke["_navigation_method_diagnostic"]
    total = [0]
    def sync():
        total[0] += 3
        return "sync"
    app = SimpleNamespace(sync_quick_settings=sync)
    def load(index):
        assert app.sync_quick_settings() == "sync"
        total[0] += index
        return index
    app.load_page = load
    seen = []
    report = diagnose(app, lambda index: seen.append(app.load_page(index)),
                      range(1, 4), probe=lambda: total[0])
    assert seen == [1, 2, 3] and report["navigation_count"] == 3
    assert report["total_delta_bytes"] == 15
    assert report["methods"]["load_page"]["inclusive_delta_bytes"] == 15
    assert report["methods"]["sync_quick_settings"]["inclusive_delta_bytes"] == 9
    assert "overlapping" in report["method_deltas"]
    assert app.load_page is load and app.sync_quick_settings is sync
    with pytest.raises(RuntimeError, match="injected navigation failure"):
        def broken(index):
            app.load_page(index)
            raise RuntimeError("injected navigation failure")
        diagnose(app, broken, range(1, 4), probe=lambda: total[0])
    assert app.load_page is load and app.sync_quick_settings is sync
    unavailable = diagnose(app, app.load_page, range(1, 4), probe=lambda: None)
    assert unavailable["total_delta_bytes"] is None
    assert unavailable["methods"]["sync_quick_settings"]["measured_calls"] == 0


def test_method_diagnostic_never_changes_formal_endurance_workload():
    import inspect
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    source = inspect.getsource(smoke["_exercise_production_endurance"])
    assert "navigation_diagnostic=bool(diagnostic_cycles and cycle_id == 2)" in source
    large = inspect.getsource(smoke["_exercise_large_project"])
    assert "range(1, 17)" in large and "first = 17" in large
    assert "navigation_diagnostic=False" in large


def test_navigation_probe_attributes_canvas_and_entry_calls_without_hiding_releases():
    from types import SimpleNamespace
    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    diagnose = smoke["_navigation_method_diagnostic"]
    total = [100]
    def create_window(*args, **kwargs):
        total[0] += 30
        return 7
    def delete(*args):
        total[0] -= 20
    canvas = SimpleNamespace(create_window=create_window, delete=delete)
    app = SimpleNamespace(canvas=canvas)
    def draw_entry():
        assert app.canvas.create_window(1, 2, window=object()) == 7
    def redraw():
        app.canvas.delete("all")
        app._draw_entry_overlay()
    app.redraw = redraw
    app._draw_entry_overlay = draw_entry
    report = diagnose(app, lambda _: app.redraw(), range(3), probe=lambda: total[0])
    rows = report["methods"]
    assert report["total_delta_bytes"] == 30
    assert rows["redraw"]["inclusive_delta_bytes"] == 30
    assert rows["_draw_entry_overlay"]["positive_delta_bytes"] == 90
    assert rows["canvas.create_window"]["positive_delta_bytes"] == 90
    assert rows["canvas.delete"]["negative_delta_bytes"] == -60
    assert rows["canvas.delete"]["measured_calls"] == 3
    assert app.redraw is redraw and app._draw_entry_overlay is draw_entry
    assert canvas.create_window is create_window and canvas.delete is delete
    with pytest.raises(RuntimeError, match="interrupted"):
        def fail(_):
            app.redraw()
            raise RuntimeError("interrupted")
        diagnose(app, fail, range(1), probe=lambda: total[0])
    assert canvas.create_window is create_window and canvas.delete is delete


def test_review_navigation_probe_distinguishes_review_from_parent_and_restores_methods():
    from types import SimpleNamespace

    smoke = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))
    diagnose = smoke["_navigation_method_diagnostic"]
    total = [0]

    def parent_redraw():
        total[0] += 10

    def render_rows():
        total[0] += 7

    app = SimpleNamespace(redraw=parent_redraw)
    review = SimpleNamespace(render_rows=render_rows)

    def change_page(index):
        app.redraw()
        review.render_rows()
        total[0] -= 5
        return index

    review.change_page = change_page
    targets = (1, 2, 3, 2, 1, 0)
    seen = []
    report = diagnose(app, lambda i: seen.append(review.change_page(i)),
                      targets, probe=lambda: total[0], review=review)
    assert seen == list(targets)
    assert report["navigation_count"] == 6
    assert report["total_delta_bytes"] == 72
    assert report["methods"]["redraw"]["inclusive_delta_bytes"] == 60
    assert report["methods"]["review.render_rows"]["inclusive_delta_bytes"] == 42
    assert report["methods"]["review.change_page"]["inclusive_delta_bytes"] == 72
    assert app.redraw is parent_redraw
    assert review.render_rows is render_rows and review.change_page is change_page

    def fail(index):
        review.change_page(index)
        raise RuntimeError("review interrupted")

    with pytest.raises(RuntimeError, match="review interrupted"):
        diagnose(app, fail, targets, probe=lambda: total[0], review=review)
    assert app.redraw is parent_redraw
    assert review.render_rows is render_rows and review.change_page is change_page


def test_endurance_thread_hints_show_blocked_worker_without_locals():
    import threading

    hints_fn = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))["_endurance_thread_hints"]
    ready = threading.Event()
    release = threading.Event()

    def blocked_worker():
        private_text = "NEVER_INCLUDE_LOCAL_CONTENT"
        ready.set()
        release.wait(5)
        assert private_text

    worker = threading.Thread(target=blocked_worker, name="PictureCapture-page-load-probe", daemon=True)
    worker.start()
    try:
        assert ready.wait(2)
        hints = hints_fn()
        hint = next(item for item in hints if item["name"] == worker.name)
        assert hint["native_id"] == worker.native_id
        assert hint["daemon"] is True
        assert any(item["function"] == "blocked_worker" for item in hint["stack"])
        assert "NEVER_INCLUDE_LOCAL_CONTENT" not in repr(hints)
        assert all(set(item) == {"module", "function"} for item in hint["stack"])
        assert len(hints) <= 16 and all(len(item["stack"]) <= 12 for item in hints)
    finally:
        release.set()
        worker.join(2)
    assert not worker.is_alive()
    assert all(item["name"] != worker.name for item in hints_fn())


def test_phase_sample_does_not_raise_closed_pillow_deferred_error(tmp_path, monkeypatch, capsys):
    """Observation must not attach workload frames to a closed image's exception."""
    import gc
    import json
    import weakref
    from types import SimpleNamespace

    from PIL import Image

    sample = runpy.run_path(str(ROOT / "scripts/gui_installed_wheel_smoke.py"))[
        "_endurance_phase_sample"]
    closed = Image.new("RGB", (1024, 1024))
    closed.close()
    decoded = Image.new("RGB", (1024, 1024))
    path = tmp_path / "lazy.png"
    decoded.save(path)

    class WorkloadOwner:
        pass

    class Tk:
        def call(self, *command):
            return ()

        def splitlist(self, result):
            return result

    def exercise():
        owner = WorkloadOwner()
        ref = weakref.ref(owner)
        sample(SimpleNamespace(tk=Tk()), 1, "large-review-closed")
        return ref

    with Image.open(path) as lazy:
        # Real Pillow states, but an isolated observation snapshot makes the
        # expected sizes independent of other images in the test process.
        monkeypatch.setattr(gc, "get_objects", lambda: [closed, lazy, decoded])
        try:
            ref = exercise()
            assert closed._im.ex.__traceback__ is None
            assert ref() is None
            report = json.loads(capsys.readouterr().out.split(
                "[production-endurance-phase] ")[-1])
            assert report["pillow_decoded_objects"] == 1
            assert report["pillow_large_objects"] == 1
            assert report["pillow_logical_pixel_bytes"] == 1024**2 * 3
            assert report["large_image_owner_hints"][0]["size"] == [1024, 1024]
            assert lazy._im is None
        finally:
            decoded.close()
