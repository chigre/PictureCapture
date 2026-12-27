"""Install the built wheel outside the checkout; run real Tk/OCR on synthetic data.

Cross-platform release smoke: no real dictionary scans, external OCR services,
model downloads, or guessed performance threshold. Record latency and peak RSS
where supported;
per-operation timeouts are correctness/liveness bounds, not benchmarks.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


def _batch_write_fixture(directory: str, index: int) -> int:
    """Spawn-safe test worker; page 0 fails while page 1 owns a pending write."""
    root = Path(directory)
    (root / f"started-{index}").touch()
    if index == 0:
        deadline = time.monotonic() + 15
        while not (root / "started-1").exists():
            if time.monotonic() >= deadline:
                raise RuntimeError("second process never started")
            time.sleep(0.01)
        raise RuntimeError("synthetic batch page failure")
    deadline = time.monotonic() + 15
    while not (root / "release").exists():
        if time.monotonic() >= deadline:
            raise RuntimeError("fixture release timed out")
        time.sleep(0.01)
    (root / f"result-{index}").write_text(str(index), encoding="utf-8")
    return index


def _exercise_batch_controls(app, pump, directory: Path) -> None:
    """Use live Tk controls and real worker threads/processes on test files."""
    from threading import Event
    from unittest.mock import patch

    directory.mkdir()
    starts = [Event() for _ in range(3)]
    releases = [Event() for _ in range(3)]
    done = []

    def worker(index, position, total):
        starts[index].set()
        if not releases[index].wait(15):
            raise RuntimeError("fixture thread release timed out")
        (directory / f"serial-{index}").write_text(str(index), encoding="utf-8")
        return index

    assert app._start_batch_task("synthetic serial", [0, 1, 2], worker,
                                 on_done=lambda *args: done.append(args),
                                 refresh_page_quality=False)
    try:
        pump(starts[0].is_set, "serial first page")
        app._toggle_batch_pause()
        releases[0].set()
        pump(lambda: app.batch_progress_var.get() >= 100 / 3 - 0.01, "serial paused after page")
        assert not starts[1].is_set() and not app._batch_pause_event.is_set()
        assert (directory / "serial-0").read_text(encoding="utf-8") == "0"
        app._toggle_batch_pause()
        pump(starts[1].is_set, "serial resume")
        app._request_batch_stop()
        releases[1].set()
        pump(lambda: bool(done) and not app._batch_active, "serial safe stop")
        assert done[0] == (2, 3, True, [0, 1], None)
        assert not starts[2].is_set() and not (directory / "serial-2").exists()
        assert (directory / "serial-1").read_text(encoding="utf-8") == "1"
    finally:
        for release in releases:
            release.set()
    print("[installed-wheel] real Tk batch pause/resume/stop and completed writes: PASS", flush=True)

    # Spawn two real processes. The first fails only once the second has
    # started; the second is held in its file-writing operation. The UI
    # must remain active until the second finishes and the pool is drained.
    parallel = directory / "parallel"
    parallel.mkdir()
    done.clear()
    errors = []
    with patch.object(app, "show_error", side_effect=lambda title, exc: errors.append((title, str(exc)))):
        assert app._start_parallel_batch_task(
            "synthetic parallel", [0, 1, 2], _batch_write_fixture,
            lambda index, *_: (str(parallel), index), max_workers=2,
            respect_cpu_workers=True, isolate_worker=True,
            on_done=lambda *args: done.append(args),
        )
        try:
            pump(lambda: (parallel / "started-1").exists() and app._batch_stop_event.is_set(),
                 "parallel worker failure")
            assert app._batch_active and not done
            assert not (parallel / "result-1").exists()
            assert not (parallel / "started-2").exists()
        finally:
            (parallel / "release").touch()
        pump(lambda: bool(done) and not app._batch_active, "parallel pool drain")
    assert errors and done[0][4] is not None
    assert done[0][:4] == (1, 3, True, [1]), done[0][:4]
    assert (parallel / "result-1").read_text(encoding="utf-8") == "1"
    assert not (parallel / "started-2").exists()
    print("[installed-wheel] real process failure drains other writer before unlock: PASS", flush=True)


def _exercise_batch_close(app, pump, directory, page, module) -> None:
    """Check real Tk close intent against a failed and then a successful writer."""
    from threading import Event
    from unittest.mock import patch
    from tkinter import TclError
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import Entry

    entered, release = Event(), Event()
    done, errors, prompts = [], [], []
    page_path = pdic_path(page)

    def fail_after_write(index, position, total):
        entered.set()
        if not release.wait(15):
            raise RuntimeError("close fixture release timed out")
        assert write_pdic(page_path, [Entry("durable-before-error", 80, 76)],
                          640, (page.stem, "@", "@"))
        raise RuntimeError("synthetic post-PDIC failure")

    def accept_close(*args, **kwargs):
        prompts.append(True)
        return True

    with patch.object(module.messagebox, "askyesno", side_effect=accept_close), patch.object(
        app, "show_error", side_effect=lambda title, exc: errors.append(str(exc))
    ):
        assert app._start_batch_task("failed close fixture", [0, 1], fail_after_write,
                                     foreground_page_edit=True,
                                     on_done=lambda *args: done.append(args),
                                     refresh_page_quality=False)
        try:
            pump(entered.is_set, "foreground write before close")
            app.on_close()
            app.on_close()  # do not open another modal for the same stop intent
            assert app._batch_active and app._batch_close_after_stop
            assert len(prompts) == 1 and app.winfo_exists()
        finally:
            release.set()
        pump(lambda: bool(done) and not app._batch_active and not app._batch_finishing,
             "failed batch close cancellation")
        assert app.winfo_exists() and not app._batch_close_after_stop
        assert errors and done[0][4] is not None
        assert [entry.word for entry in app.entries] == ["durable-before-error"]
        assert [entry.word for entry in read_pdic(page_path)] == ["durable-before-error"]
        assert app._batch_reload_required_page is None
        assert "已取消自动退出" in app.status_var.get()

    print("[installed-wheel] failed batch close refused; durable PDIC restored: PASS", flush=True)

    entered.clear()
    release.clear()
    done.clear()
    prompts.clear()
    destroyed = []
    original_destroy = app.destroy

    def record_destroy():
        original_destroy()
        destroyed.append(True)

    def final_worker(index, position, total):
        entered.set()
        if not release.wait(15):
            raise RuntimeError("final close fixture release timed out")
        (directory / "close-finished").write_text(str(index), encoding="utf-8")
        return index

    with patch.object(module.messagebox, "askyesno", side_effect=accept_close), patch.object(
        app, "destroy", side_effect=record_destroy
    ):
        assert app._start_batch_task("safe close fixture", [0, 1], final_worker,
                                     on_done=lambda *args: done.append(args),
                                     refresh_page_quality=False)
        try:
            pump(entered.is_set, "active writer before safe close")
            app.on_close()
            assert app.winfo_exists() and app._batch_active
            assert not (directory / "close-finished").exists()
        finally:
            release.set()
        deadline = time.monotonic() + 20
        while not destroyed and time.monotonic() < deadline:
            try:
                app.update()
            except TclError:
                if not destroyed:
                    raise
            time.sleep(0.01)
        assert destroyed and done[0] == (1, 2, True, [0], None)
        assert (directory / "close-finished").read_text(encoding="utf-8") == "0"
        assert [entry.word for entry in read_pdic(page_path)] == ["durable-before-error"]
    print("[installed-wheel] active batch safely stopped and real Tk root destroyed: PASS", flush=True)


def _fixture_font(size: int):
    """Use a scalable, machine-local font; never require a network font fetch."""
    from PIL import ImageFont
    if sys.platform == "win32":
        candidates = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf"]
    elif sys.platform == "darwin":
        candidates = [Path("/System/Library/Fonts/Supplemental/Arial.ttf")]
    else:
        candidates = [Path("DejaVuSans.ttf")]
    for candidate in candidates:
        try:
            return ImageFont.truetype(str(candidate), size)
        except OSError:
            continue
    # Pillow ships a scalable default face in the locked runtime.
    return ImageFont.load_default(size=size)


def _process_memory_bytes() -> tuple[int, int]:
    """Current and peak resident/working-set bytes, without new dependencies."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.argtypes = []
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        read = psapi.GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD]
        read.restype = wintypes.BOOL
        if not read(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(counters.WorkingSetSize), int(counters.PeakWorkingSetSize)
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        current = subprocess.check_output(
            ["ps", "-o", "rss=", "-p", str(os.getpid())], text=True, timeout=10
        )
        return int(current.strip()) * 1024, int(peak)
    with open("/proc/self/status", encoding="ascii") as status:
        for line in status:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024, int(peak * 1024)
    raise RuntimeError("Unable to observe current process resident memory")


def _close_smoke_review(app, pump, review, description: str) -> None:
    """Exercise real close wiring, including private section-variable ownership."""
    import weakref

    keys = ("display", "digit", "accent", "ocr", "network", "reference")
    refs = [weakref.ref(review._review_right_sections[key]["title_var"]) for key in keys]
    shared = review.focused_page_range_var
    review._close_review()
    pump(lambda: app.review_window is None, description)
    assert not review._review_right_sections, "closed review retained section records"
    assert all(ref() is None for ref in refs), "closed review retained section Tk variables"
    assert app.page_range_spec_var is shared, "review replaced shared page range"


def _navigation_method_diagnostic(app, navigate, indices, *, probe=None, review=None, clock=None):
    """Bounded test-only attribution, with nested methods reported separately.

    Allocator deltas are inclusive and can overlap; never sum them as leak
    estimates. Timing-only runs avoid native allocator sampling overhead.
    The wrapper retains no image data, arguments or results.
    """
    from contextlib import ExitStack
    from functools import wraps
    from unittest.mock import patch

    if probe is not None and clock is not None:
        raise ValueError("Use separate timing and allocator diagnostics")
    if probe is None:
        probe = lambda: None

    names = (
        "load_page", "redraw", "_get_cached_display_geometry",
        "sync_quick_settings", "_set_page_list_selection",
        "_restore_workspace_layout", "_save_session_state",
        "_save_current_page_by_mode", "_sort_entries_reading_order",
        "_current_page_quality_text",
        "_get_cached_display_photo", "_draw_entry_overlay",
        "_draw_review_entry_highlight", "_draw_page_sections",
        "_draw_percentage_rulers", "_apply_current_appearance",
        "_attach_tooltip", "_style_entry_editor", "_candidate_for_entry",
    )
    canvas_names = (
        "delete", "create_image", "create_window", "create_line",
        "create_text", "create_rectangle", "create_polygon",
    )
    rows = {}
    def wrap(name, original):
        stats = rows[name] = {
            "calls": 0, "measured_calls": 0, "inclusive_delta_bytes": 0,
            "positive_delta_bytes": 0, "negative_delta_bytes": 0,
        }
        if clock is not None:
            stats["inclusive_elapsed_ns"] = 0
            stats["max_elapsed_ns"] = 0
        @wraps(original)
        def measured(*args, **kwargs):
            before = probe()
            started = clock() if clock is not None else None
            try:
                return original(*args, **kwargs)
            finally:
                if clock is not None:
                    elapsed = clock() - started
                    stats["inclusive_elapsed_ns"] += elapsed
                    stats["max_elapsed_ns"] = max(stats["max_elapsed_ns"], elapsed)
                after = probe()
                stats["calls"] += 1
                if before is not None and after is not None:
                    stats["measured_calls"] += 1
                    delta = after - before
                    stats["inclusive_delta_bytes"] += delta
                    stats["positive_delta_bytes"] += max(0, delta)
                    stats["negative_delta_bytes"] += min(0, delta)
        return measured

    with ExitStack() as stack:
        def instrument(owner, name, label):
            original = getattr(owner, name, None)
            if callable(original):
                stack.enter_context(patch.object(owner, name, wrap(label, original)))

        for name in names:
            instrument(app, name, name)
        canvas = getattr(app, "canvas", None)
        if canvas is not None:
            for name in canvas_names:
                instrument(canvas, name, f"canvas.{name}")
        if review is not None:
            for name in (
                "change_page", "save", "_take_prefetched_page",
                "_request_render_rows", "render_rows", "_clear_review_workspace",
                "_ordinary_review_photo", "_update_active_crop_preview",
                "_schedule_adjacent_preload", "_refresh_editor_ocr_compare",
                "_set_editor_membership_color", "set_active",
            ):
                instrument(review, name, f"review.{name}")
        before = probe()
        started = clock() if clock is not None else None
        for index in indices:
            navigate(index)
        total_elapsed = clock() - started if clock is not None else None
        after = probe()
    return {
        "navigation_count": len(indices),
        "total_delta_bytes": after - before if before is not None and after is not None else None,
        "methods": rows,
        "total_elapsed_ns": total_elapsed,
        "method_timings": "inclusive, overlapping; timing-only diagnostic" if clock is not None else None,
        "method_deltas": "inclusive, overlapping; process-wide allocator estimates",
    }


def _navigation_native_probe():
    """Bind the low-overhead glibc probe once for a short diagnostic only."""
    if not sys.platform.startswith("linux"):
        return lambda: None
    import ctypes
    class MallInfo2(ctypes.Structure):
        _fields_ = [(name, ctypes.c_size_t) for name in (
            "arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks",
            "fsmblks", "uordblks", "fordblks", "keepcost",
        )]
    try:
        libc = ctypes.CDLL("libc.so.6")
        query = libc.mallinfo2
        query.argtypes = []
        query.restype = MallInfo2
    except (OSError, AttributeError):
        return lambda: None

    def read():
        info = query()
        return int(info.uordblks + info.hblkhd)
    return read


def _exercise_large_project(app, pump, directory: Path, *, cycle_id=None,
                            navigation_diagnostic=False, navigation_timing_diagnostic=False) -> dict:
    """128 distinct scans, 1,024 markers, full traversal and repeated browsing."""
    import hashlib
    from contextlib import closing
    from PIL import Image, ImageDraw
    from picture_capture import __version__
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    root = directory.resolve()
    root.mkdir()
    ensure_project_storage(root, __version__)
    size = (1600, 2200)
    count = 128
    markers = [(80, 200 + n * 220) for n in range(8)]
    settings = AppSettings(
        review_network_lookup_enabled=False,
        columns=1, layout_columns_policy="fixed", column_width=1440,
        start_y=100, bottom_y=2100, manual_x=80, character_height=110,
        row_padding=8, ordinary_auto_layout=False, layout_scale_enabled=False,
    )
    settings.to_json(settings_path(root))
    pages = [root / f"volume-{i:03d}.png" for i in range(count)]
    hashes = []

    def expected_rows(index):
        return [(f"entry-{index:03d}-{n}", x, y) for n, (x, y) in enumerate(markers)]

    font = _fixture_font(40)
    for i, page in enumerate(pages):
        with closing(Image.new("RGB", size, "white")) as image:
            draw = ImageDraw.Draw(image)
            try:
                for word, x, y in expected_rows(i):
                    draw.text((x + 35, y + 15), word, font=font, fill="black")
                    for offset in (70, 100):
                        draw.line((x + 35, y + offset, 1200, y + offset), fill=(90, 90, 90), width=2)
            finally:
                # ImageDraw holds a native reference to the pixel core even
                # after Image.close(). Do not carry the last fixture into
                # navigation or allocator checkpoints.
                del draw
            image.putpixel((0, 0), (i, 83, 157))
            image.save(page, dpi=(300, 300))
        hashes.append(hashlib.sha256(page.read_bytes()).hexdigest())
        assert write_pdic(pdic_path(page), [Entry(*row) for row in expected_rows(i)],
                          size[0], (page.stem, "@", "@"))

    def verify(index, corrected=False):
        assert app.current_index == index and app.current_page == pages[index]
        assert app.image.size == size and app.image.getpixel((0, 0)) == (index, 83, 157)
        rows = expected_rows(index)
        if corrected:
            rows[0] = ("corrected-stress-marker", *markers[0])
        assert [(e.word, e.x, e.y) for e in app.entries] == rows

    def sample(label):
        pump(lambda: not app._ui_worker_key_active("page-load"), label)
        current, peak = _process_memory_bytes()
        assert current > 0 and peak > 0
        value = {"stage": label, "rss_bytes": current, "peak_rss_bytes": peak}
        if cycle_id is not None and label.startswith(("traversal-", "repeat-")):
            # The existing bounded checkpoints also expose native allocation
            # growth across the actual 128-page traversal, not a new workload.
            value["cycle"] = cycle_id
            value.update(_native_malloc_snapshot())
        print("[installed-wheel-stress] " + json.dumps(value, sort_keys=True), flush=True)
        return value

    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-fixtures")
    started = time.perf_counter()
    app._load_project(root)
    pump(lambda: app.current_page == pages[0] and app.image is not None,
         "128-page project open")
    open_seconds = time.perf_counter() - started
    assert len(app.project.images) == count
    verify(0)
    samples = [sample("initial")]
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-open")
    timings = []

    def navigate(index):
        start = time.perf_counter()
        assert app._request_page_load(index)
        pump(lambda: app.current_page == pages[index] and app._pending_page_index is None,
             f"stress page {index}")
        timings.append(time.perf_counter() - start)
        verify(index)

    first = 1
    if navigation_diagnostic:
        # Use the original first 16 pages, not extra navigation. All
        # integrity checks still execute. Never instrument formal endurance.
        report = _navigation_method_diagnostic(
            app, navigate, range(1, 17), probe=_navigation_native_probe(),
        )
        report["cycle"] = cycle_id
        print("[navigation-method-diagnostic] " + json.dumps(report, sort_keys=True), flush=True)
        samples.append(sample("traversal-16"))
        first = 17
    for index in range(first, count):
        navigate(index)
        if index % 16 == 0 or index == count - 1:
            samples.append(sample(f"traversal-{index}"))

    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-traversal")
    # Repeat the same widely spaced working set to expose retained images
    # and progressive memory growth after the initial filesystem warm-up.
    repeated = [0, 127, 16, 111, 32, 95, 48, 79, 64, 63, 80, 47, 96, 31, 112, 15]
    round_metrics = []
    for round_index in range(3):
        start = len(timings)
        if navigation_timing_diagnostic and round_index == 2:
            # Same final repeated traversal in early and late short cycles.
            # Do not sample the native allocator while measuring wall time.
            report = _navigation_method_diagnostic(
                app, navigate, repeated, clock=time.perf_counter_ns,
            )
            report["cycle"] = cycle_id
            report["round"] = round_index + 1
            print("[navigation-timing-diagnostic] " + json.dumps(report, sort_keys=True), flush=True)
        else:
            for index in repeated:
                navigate(index)
        round_metrics.append({
            "round": round_index + 1,
            "navigation_p50_seconds": round(statistics.median(timings[start:]), 4),
        })
        samples.append(sample(f"repeat-{round_index + 1}"))

    navigate(0)
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-before-review")
    # Real proofreading navigation under the new optional pixel budget.
    # Keep source geometry/words intact even when a cache build is refused.
    from picture_capture.ui import review_page_lifecycle as review_owner
    app.autosave_var.set(False)
    app.toggle_autosave()
    app.open_review()
    review = app.review_window
    assert review is not None

    def await_review(index):
        pump(lambda: app.current_page == pages[index]
             and review._rendered_page_stem == pages[index].stem
             and len(review.vars) == len(review.simplified_vars) == len(markers),
             f"stress proofreading page {index}")
        verify(index)
        assert [var.get() for var in review.vars] == [row[0] for row in expected_rows(index)]

    await_review(0)
    samples.append(sample("review-open"))
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-review-open")
    review_cache_max = 0
    review_cache_crop_max = 0
    review_navigation = []
    def navigate_review(target):
        nonlocal review_cache_max, review_cache_crop_max
        start = time.perf_counter()
        review.change_page(target - app.current_index)
        await_review(target)
        review_navigation.append(time.perf_counter() - start)

        def prefetch_idle():
            with review._prefetch_lock:
                return not review._prefetch_inflight

        pump(prefetch_idle, "settled optional review prefetch")
        with review._prefetch_lock:
            cached = review._prefetched_pages
            assert all(abs(index - target) == 1 for index in cached)
            estimate = sum(review_owner._prefetch_payload_pixel_bytes(value)
                           for value in cached.values())
            assert estimate <= review_owner._REVIEW_PREFETCH_CACHE_BYTES
            review_cache_max = max(review_cache_max, estimate)
            crop_bytes = sum(review_owner._prefetch_pixel_bytes(crop.size)
                             for value in cached.values() for crop in value["review_crops"])
            review_cache_crop_max = max(review_cache_crop_max, crop_bytes)
            if review.review_zoom_auto:
                assert all(not value["review_crops"] or value.get("review_auto_crop_witness")
                           for value in cached.values()), "Automatic Review retained unverified fixed-zoom crops"
        samples.append(sample(f"review-page-{target}"))

    review_targets = (1, 2, 3, 2, 1, 0)
    if navigation_diagnostic:
        report = _navigation_method_diagnostic(
            app, navigate_review, review_targets, probe=_navigation_native_probe(),
            review=review,
        )
        report["cycle"] = cycle_id
        print("[review-navigation-method-diagnostic] " + json.dumps(report, sort_keys=True), flush=True)
    else:
        for target in review_targets:
            navigate_review(target)
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-review-navigated")
    _close_smoke_review(app, pump, review, "close stress proofreading")
    samples.append(sample("review-closed"))
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-review-closed")
    print("[installed-wheel-stress] real review navigation and bounded adjacent pixel cache: PASS", flush=True)

    app.entries[0].word = "corrected-stress-marker"
    app.save_pdic(silent=True, sync_editors=False)
    app.redraw()
    assert app._request_page_load(127)
    pump(lambda: app.current_page == pages[127] and app._pending_page_index is None,
         "leave stress correction")
    verify(127)
    assert app._request_page_load(0)
    pump(lambda: app.current_page == pages[0] and app._pending_page_index is None,
         "reopen stress correction")
    verify(0, corrected=True)
    assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(pages[0]))] == [
        ("corrected-stress-marker", *markers[0]), *expected_rows(0)[1:]
    ]
    for index, page in enumerate(pages):
        assert hashlib.sha256(page.read_bytes()).hexdigest() == hashes[index]
        if index:
            assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(page))] == expected_rows(index)
    samples.append(sample("final"))
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-before-batch-crop")
    print("[installed-wheel] 128-page/1024-marker full traversal and repeated navigation: PASS", flush=True)

    # Actual selected-scope postproduction command, with two spawned CPU
    # workers and coordinator-owned log. No mocked crop or file publication.
    from PIL import ImageChops
    from picture_capture.persistence.project_storage import crop_settings_path, crop_log_path, qt_root
    from picture_capture.crop.single_line_parallel import configured_single_line_workers
    config = crop_settings_path(root, "_CropSettings.json")
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({"parallel_workers": 2}), encoding="utf-8")
    assert configured_single_line_workers(root) == 2
    app.page_range_var.set("to_end")
    assert app.selected_page_indices() == list(range(count))
    start = time.perf_counter()
    app.split_single_lines_selected_scope()
    assert app._batch_active and app._batch_parallel, app.status_var.get()
    # Heartbeat verifies progress without mistaking a long valid batch for a
    # stuck GUI. Absolute deadline also bounds a continuously slow run.
    deadline = time.monotonic() + 180
    while app._batch_active:
        previous = app.batch_progress_var.get()
        pump(lambda: not app._batch_active or app.batch_progress_var.get() > previous,
             "large selected-scope crop progress")
        assert time.monotonic() < deadline, "large crop batch exceeded liveness bound"
    crop_seconds = time.perf_counter() - start
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-after-batch-crop-before-verify")
    assert not app._batch_finishing
    assert "共 1024 行" in app.status_var.get(), app.status_var.get()
    output = qt_root(root) / "PSW"
    rows = crop_log_path(root).read_text(encoding="utf-8").splitlines()
    assert len(rows) == 1 + count * len(markers)
    assert rows[0].startswith("# coordinate_space=source_image_pixels;")
    by_page = {}
    filenames = set()
    for row in rows[1:]:
        page_name, filename, *coordinates = row.split("\t")
        assert filename not in filenames
        filenames.add(filename)
        by_page.setdefault(page_name, []).append((filename, tuple(map(int, coordinates))))
    assert set(by_page) == {page.name for page in pages}
    assert {path.name for path in output.glob("*.png")} == filenames
    assert not list(output.glob("*.PSWords"))  # postproduction is manifest-free
    for index, page in enumerate(pages):
        assert len(by_page[page.name]) == len(markers)
        from contextlib import closing, ExitStack
        # The parity checker owns its own decoded page and crop buffers.
        # Do not allow fixture allocations to pollute application RSS.
        with closing(Image.open(page)) as original:
            for filename, (x, y, width, height) in by_page[page.name]:
                assert 0 <= x < x + width <= size[0] and 0 <= y < y + height <= size[1]
                with ExitStack() as stack:
                    exported = stack.enter_context(closing(Image.open(output / filename)))
                    expected = stack.enter_context(closing(original.crop((x, y, x + width, y + height))))
                    assert exported.size == expected.size
                    actual_rgb = stack.enter_context(closing(exported.convert("RGB")))
                    expected_rgb = stack.enter_context(closing(expected.convert("RGB")))
                    diff = stack.enter_context(closing(ImageChops.difference(actual_rgb, expected_rgb)))
                    assert diff.getbbox() is None
        assert hashlib.sha256(page.read_bytes()).hexdigest() == hashes[index]
        expected = expected_rows(index)
        if index == 0:
            expected[0] = ("corrected-stress-marker", *markers[0])
        assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(page))] == expected
    app.page_range_var.set("current")
    samples.append(sample("after-batch-crop"))
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "large-after-pixel-verification")
    print("[installed-wheel-stress] 128-page parallel crop, 1024 PNGs and log/pixel parity: PASS", flush=True)
    return {
        "pages": count, "dimensions": list(size), "markers": count * len(markers),
        "navigation_count": len(timings) + 2,
        "open_seconds": round(open_seconds, 4),
        "navigation_p50_seconds": round(statistics.median(timings), 4),
        "navigation_p95_seconds": round(sorted(timings)[int(.95 * (len(timings) - 1))], 4),
        "rounds": round_metrics, "memory_samples": samples,
        "review_navigation_count": len(review_navigation),
        "review_navigation_p50_seconds": round(statistics.median(review_navigation), 4),
        "review_cache_max_estimated_pixel_bytes": review_cache_max,
        "review_cache_crop_max_estimated_pixel_bytes": review_cache_crop_max,
        "parallel_crop_seconds": round(crop_seconds, 4),
        "parallel_crop_workers": 2,
        "parallel_crop_images": len(filenames),
        "parallel_crop_images_per_second": round(len(filenames) / crop_seconds, 2),
        "source_images_unchanged": True, "all_page_markers_verified": True,
    }


def _exercise_thousand_page_index(app, pump, directory: Path) -> dict:
    """Real 1,000-page index, sidecar metadata, sorting and sparse navigation."""
    import hashlib
    from PIL import Image
    from picture_capture import __version__
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    root = directory.resolve()
    root.mkdir()
    ensure_project_storage(root, __version__)
    count = 1000
    size = (320, 480)
    bookmarks = [0, 249, 499, 749, 999]
    settings = AppSettings(
        review_network_lookup_enabled=False,
        columns=1, layout_columns_policy="fixed", column_width=280,
        start_y=30, bottom_y=450, manual_x=20, character_height=48,
        row_padding=4, ordinary_auto_layout=False, layout_scale_enabled=False,
        page_bookmarks=[f"index-{i:04d}" for i in bookmarks],
        page_list_show_thumbnails=False,
    )
    settings.to_json(settings_path(root))
    pages = [root / f"index-{i:04d}.png" for i in range(count)]

    def rows(index):
        return [(f"index-{index:04d}-{n}", 20, 60 + n * 70)
                for n in range(1 + index % 5)]

    def marker(index):
        return (index % 256, index // 256, 151)

    hashes = []
    for index, page in enumerate(pages):
        with Image.new("RGB", size, "white") as image:
            image.putpixel((0, 0), marker(index))
            image.save(page, dpi=(300, 300))
        hashes.append(hashlib.sha256(page.read_bytes()).hexdigest())
        assert write_pdic(pdic_path(page), [Entry(*row) for row in rows(index)],
                          size[0], (page.stem, "@", "@"))

    start = time.perf_counter()
    app._load_project(root)
    pump(lambda: app.current_page == pages[0] and app.image is not None,
         "1000-page index project open")
    open_seconds = time.perf_counter() - start
    assert len(app.project.images) == count
    assert set(app.page_list.get_children("")) == {str(i) for i in range(count)}
    pump(lambda: app._page_meta_job is None, "1000-page metadata sweep")
    metadata_seconds = time.perf_counter() - start
    for index in range(count):
        values = app.page_list.item(str(index), "values")
        assert values[1] == pages[index].stem
        assert int(values[3]) == len(rows(index))
        assert bool(values[0]) == (index in bookmarks)
    app.page_range_var.set("bookmarks")
    assert app.selected_page_indices() == bookmarks
    app.page_range_var.set("current")

    # Explicitly exercise both real Tk sort orders, keeping stable page ids.
    app._page_list_sort_column = None
    sort_times = []
    for reverse in (False, True):
        started = time.perf_counter()
        app._sort_page_list("lined")
        sort_times.append(time.perf_counter() - started)
        order = [int(iid) for iid in app.page_list.get_children("")]
        assert len(order) == count and set(order) == set(range(count))
        assert [len(rows(i)) for i in order] == sorted(
            (len(rows(i)) for i in range(count)), reverse=reverse,
        )

    timings = []
    for index in (999, 1, 749, 249, 500, 997, 42, 499, 0):
        start = time.perf_counter()
        assert app._request_page_load(index)
        pump(lambda: app.current_page == pages[index] and app._pending_page_index is None,
             f"1000-page index navigation {index}")
        timings.append(time.perf_counter() - start)
        assert app.current_index == index and app.image.getpixel((0, 0)) == marker(index)
        assert [(e.word, e.x, e.y) for e in app.entries] == rows(index)
        assert tuple(app.page_list.selection()) == (str(index),)
    for index, page in enumerate(pages):
        assert hashlib.sha256(page.read_bytes()).hexdigest() == hashes[index]
        assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(page))] == rows(index)
    current, peak = _process_memory_bytes()
    print("[installed-wheel-stress] 1000-page index, metadata, sorting, bookmarks and navigation: PASS", flush=True)
    return {
        "pages": count, "markers": sum(len(rows(i)) for i in range(count)),
        "open_seconds": round(open_seconds, 4),
        "metadata_ready_seconds": round(metadata_seconds, 4),
        "sort_ascending_seconds": round(sort_times[0], 4),
        "sort_descending_seconds": round(sort_times[1], 4),
        "navigation_p50_seconds": round(statistics.median(timings), 4),
        "navigation_count": len(timings),
        "rss_bytes": current, "peak_rss_bytes": peak,
        "all_markers_and_source_images_verified": True,
    }


def _attest_cpu_ocr_job(*args):
    """Report the PID of the actual shipped page job, not a synthetic task."""
    from picture_capture.ocr.batch_cpu_pool import cpu_batch_ocr_page_job
    return os.getpid(), cpu_batch_ocr_page_job(*args)


def _linux_process_tree_rss(proc_root, root_pid, page_size):
    """Best-effort simultaneous RSS sample of root and reachable descendants.

    /proc is not an atomic snapshot: transient/exited or unreadable processes
    may be missed and shared resident pages can be counted multiple times.
    Parse stat after the final ')' because process names can contain spaces
    and parentheses. Scan all processes to include children of worker threads.
    """
    records = {}
    try:
        for directory in proc_root.iterdir():
            if not directory.name.isdecimal():
                continue
            try:
                raw = (directory / "stat").read_text(encoding="ascii", errors="replace")
                _, separator, fields = raw.rpartition(")")
                if not separator:
                    continue
                values = fields.split()
                parent, pages = int(values[1]), int(values[21])
                if pages >= 0:
                    records[int(directory.name)] = (parent, pages * page_size)
            except (OSError, ValueError, IndexError):
                continue
    except OSError:
        return None
    if root_pid not in records or records[root_pid][1] <= 0:
        return None
    children = {}
    for pid, (parent, _) in records.items():
        children.setdefault(parent, []).append(pid)
    seen = {root_pid}
    pending = [root_pid]
    while pending:
        for pid in children.get(pending.pop(), ()):
            if pid not in seen:
                seen.add(pid)
                pending.append(pid)
    root_rss = records[root_pid][1]
    descendants = sum(records[pid][1] for pid in seen if pid != root_pid)
    return root_rss, descendants, len(seen) - 1


class _BatchTreeRssSampler:
    """Linux-only diagnostic; never used for production memory admission."""

    def __init__(self, *, enabled=True, interval=0.1):
        self.enabled = enabled
        self.interval = interval
        self.samples = 0
        self.missing_samples = 0
        self.descendant_samples = 0
        self.peak_root = self.peak_descendants = self.peak_tree = self.max_descendants = 0
        self.thread = None
        self.status = "not_requested" if not enabled else "unsupported_platform"

    def _sample(self):
        result = _linux_process_tree_rss(Path("/proc"), os.getpid(), self.page_size)
        if result is None:
            self.missing_samples += 1
            return
        root, descendants, count = result
        self.samples += 1
        self.descendant_samples += int(descendants > 0)
        self.peak_root = max(self.peak_root, root)
        self.peak_descendants = max(self.peak_descendants, descendants)
        self.peak_tree = max(self.peak_tree, root + descendants)
        self.max_descendants = max(self.max_descendants, count)

    def __enter__(self):
        if not self.enabled or not sys.platform.startswith("linux"):
            return self
        from threading import Event, Thread

        self.status = "unavailable"
        try:
            self.page_size = os.sysconf("SC_PAGE_SIZE")
            if self.page_size <= 0:
                return self
        except (OSError, ValueError):
            return self
        self.stop = Event()
        self._sample()
        def sample_until_stopped():
            while not self.stop.wait(self.interval):
                self._sample()
        self.thread = Thread(target=sample_until_stopped, name="batch-rss-diagnostic", daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_):
        if self.thread is not None:
            self.stop.set()
            self.thread.join()
            self._sample()
            if self.samples:
                self.status = "sampled" if self.descendant_samples else "no_descendant_observed"

    def report(self):
        return {
            "status": self.status, "interval_seconds": self.interval,
            "samples": self.samples, "missing_samples": self.missing_samples,
            "descendant_samples": self.descendant_samples,
            "sampled_peak_root_rss_bytes": self.peak_root if self.samples else None,
            "sampled_peak_descendant_rss_bytes": self.peak_descendants if self.descendant_samples else None,
            "sampled_peak_tree_rss_bytes": self.peak_tree if self.descendant_samples else None,
            "max_observed_descendants": self.max_descendants if self.samples else None,
            "scope": "Linux sampled root plus reachable descendants; RSS sums double-count shared pages; "
                     "short-lived/exited processes can be missed; not a hard cap or true peak",
        }


def _native_ocr_comparison(serial: dict, parallel: dict) -> dict:
    """Summarize measured, equal-workload acceptance without a speed gate."""
    import math
    if (serial["pages"], serial["exact_texts"]) != (parallel["pages"], parallel["exact_texts"]):
        raise RuntimeError("native OCR workloads differ")
    if serial["source_hashes"] != parallel["source_hashes"] or serial["sidecar_hashes"] != parallel["sidecar_hashes"]:
        raise RuntimeError("native OCR output parity failed")
    first, second = serial["seconds"], parallel["seconds"]
    if not all(math.isfinite(value) and value > 0 for value in (first, second)):
        raise RuntimeError("invalid native OCR timing")
    return {
        "speedup": round(first / second, 4),
        "wall_time_reduction_percent": round(100 * (1 - second / first), 2),
        "source_and_sidecar_byte_parity": True,
        "memory_scope": "GUI process only; excludes child worker RSS",
        "process_tree_memory_scope": "Separate sampled Linux RSS diagnostic in each run; no hard cap",
        "timing_scope": "one installed-wheel synthetic workload per mode; controlled two-worker admission",
    }


def _exercise_batch_native_ocr(app, pump, directory: Path, module, *, parallel=False, cycle_id=None) -> dict:
    """Real native OCR over existing PDIC markers on multiple distinct pages."""
    import hashlib
    from contextlib import closing
    from unittest.mock import patch
    from PIL import Image, ImageDraw
    from picture_capture import __version__, processing_core
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.ocr.text_io import import_ocred
    from picture_capture.persistence.project_storage import ensure_project_storage, qt_root, settings_path

    root = directory.resolve()
    root.mkdir()
    ensure_project_storage(root, __version__)
    count = 16
    size = (1600, 2200)
    markers = [(80, 300), (80, 1000)]
    # Each page has a unique pair: repeated phrases on every page would
    # fail to detect cross-page recognition/result-association errors.
    def expected(index):
        return [f"Picture Capture {123 + index}", f"Dictionary Entry {456 + index}"]
    settings = AppSettings(
        review_network_lookup_enabled=False,
        columns=1, layout_columns_policy="fixed", column_width=1440,
        start_y=100, bottom_y=2100, manual_x=80, character_height=160,
        row_padding=10, ordinary_auto_layout=False, layout_scale_enabled=False,
        ocr_engine="tesseract", ocr_language="eng", tesseract_language="eng",
        ocr_replace=False,
    )
    settings.to_json(settings_path(root))
    pages = [root / f"ocr-{i:03d}.png" for i in range(count)]
    font = _fixture_font(60)
    hashes = []
    for i, page in enumerate(pages):
        entries = [Entry(f"before-{i}-{n}", *xy) for n, xy in enumerate(markers)]
        with closing(Image.new("RGB", size, "white")) as image:
            source, effective, analysis, geometry = processing_core._page_geometry_context(
                image, settings, i,
            )
            try:
                boxes = [processing_core.line_box(entry, geometry, source, effective)
                         for entry in entries]
            finally:
                for temporary in {id(item): item for item in (source, analysis)
                                  if item is not image}.values():
                    temporary.close()
            draw = ImageDraw.Draw(image)
            try:
                for box, word in zip(boxes, expected(i)):
                    assert box[2] - box[0] >= 1000 and box[3] - box[1] >= 140, box
                    draw.text((box[0] + 40, box[1] + 25), word, font=font, fill="black")
            finally:
                del draw
            image.putpixel((0, 0), (i, 73, 141))
            image.save(page, dpi=(300, 300))
        assert write_pdic(pdic_path(page), entries, size[0], (page.stem, "@", "@"))
        hashes.append(hashlib.sha256(page.read_bytes()).hexdigest())

    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "batch-ocr-fixtures")
    app._load_project(root)
    pump(lambda: app.current_page == pages[0] and app.image is not None,
         "native batch OCR project open")
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "batch-ocr-open")
    assert app.settings.ocr_engine == "tesseract"
    from picture_capture.ocr.batch_cpu_pool import cpu_batch_ocr_page_job
    from picture_capture.runtime import resource_budget
    from contextlib import ExitStack

    worker_pids = set()
    start_parallel = app._start_parallel_batch_task

    def observe_parallel(title, items, worker, builder, **kwargs):
        assert worker is cpu_batch_ocr_page_job
        assert kwargs["max_workers"] == 2 and kwargs["foreground_page_edit"]
        assert kwargs.get("result_consumer") is None

        def consume(_item, result):
            pid, count = result
            assert pid != os.getpid()
            worker_pids.add(pid)
            return count

        return start_parallel(title, items, _attest_cpu_ocr_job, builder,
                              **dict(kwargs, result_consumer=consume))

    # Compare the same native thread policy and source fixtures. The wrapper
    # observes actual child PIDs without altering the shipped page job.
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, {
            "PICTURE_CAPTURE_BATCH_OCR_CPU_POOL": "1" if parallel else "0",
            "OMP_THREAD_LIMIT": "1",
        }))
        stack.enter_context(patch.object(module.messagebox, "askyesno", return_value=True))
        if parallel:
            # Admission and process execution are distinct contracts. Unknown
            # available memory (including macOS) must conservatively select
            # one worker; a known sufficient synthetic budget must still
            # exercise two real spawned workers and exact output parity.
            with patch.object(resource_budget, "available_memory_bytes", return_value=None):
                assert resource_budget.tesseract_batch_workers(count, cpus=4) == 1
            stack.enter_context(patch.object(resource_budget, "available_memory_bytes",
                                             return_value=2 * 1024**3))
            stack.enter_context(patch.object(resource_budget, "effective_cpu_count", return_value=4))
            assert resource_budget.tesseract_batch_workers(count) == 2
            stack.enter_context(patch.object(app, "_start_parallel_batch_task", side_effect=observe_parallel))
        with _BatchTreeRssSampler(enabled=cycle_id is None) as tree_memory:
            start = time.perf_counter()
            app.batch_ocr()
            assert app._batch_active and app._batch_foreground_pages, app.status_var.get()
            assert app._batch_parallel == parallel, "requested native OCR mode was not dispatched"
            deadline = time.monotonic() + 180
            while app._batch_active:
                previous = app.batch_progress_var.get()
                pump(lambda: not app._batch_active or app.batch_progress_var.get() > previous,
                     "native batch OCR progress")
                assert time.monotonic() < deadline, "native batch OCR exceeded liveness bound"
            elapsed = time.perf_counter() - start
    if parallel:
        assert len(worker_pids) == 2, worker_pids
    assert not app._batch_finishing
    assert app._batch_reload_required_page is None
    assert "批量 OCR 完成：32 个词条" == app.status_var.get(), app.status_var.get()
    assert [e.word for e in app.entries] == expected(0)
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "batch-ocr-completed")
    for index, page in enumerate(pages):
        assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(page))] == [
            (word, *xy) for word, xy in zip(expected(index), markers)
        ]
        assert import_ocred(qt_root(root) / f"{page.stem}.OCRed") == expected(index)
        assert hashlib.sha256(page.read_bytes()).hexdigest() == hashes[index]
    assert app._request_page_load(count - 1)
    pump(lambda: app.current_page == pages[-1] and app._pending_page_index is None,
         "reopen final OCR batch page")
    assert [e.word for e in app.entries] == expected(count - 1)
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "batch-ocr-reopened")
    current, peak = _process_memory_bytes()
    sidecar_hashes = [
        (hashlib.sha256(pdic_path(page).read_bytes()).hexdigest(),
         hashlib.sha256((qt_root(root) / f"{page.stem}.OCRed").read_bytes()).hexdigest())
        for page in pages
    ]
    print(f"[installed-wheel-stress] 16-page native batch OCR (parallel={parallel}), "
          f"32 exact texts and durable source coordinates; child PIDs={sorted(worker_pids)}: PASS", flush=True)
    return {
        "pages": count, "exact_texts": count * len(markers),
        "parallel": parallel, "worker_pids": sorted(worker_pids),
        "admission_scope": "controlled two-worker budget" if parallel else "serial",
        "source_hashes": hashes, "sidecar_hashes": sidecar_hashes,
        "seconds": round(elapsed, 4),
        "entries_per_second": round(count * len(markers) / elapsed, 2),
        "rss_bytes": current, "peak_rss_bytes": peak,
        "process_tree_rss": tree_memory.report(),
        "all_sources_unchanged": True,
    }


def _exercise_high_resolution(app, pump, directory: Path, *, cycle_id=None) -> dict:
    """Native OCR -> durable PDIC/OCRed -> GUI crop export on large scans."""
    import hashlib
    from contextlib import closing
    from PIL import Image, ImageChops, ImageDraw
    from picture_capture import __version__, processing_core
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.ocr.text_io import import_ocred
    from picture_capture.persistence.project_storage import (
        ensure_project_storage, qt_root, settings_path, simplified_review_path_for_image,
    )
    from picture_capture.proofreading.simplified_review import entry_key, read_records

    root = directory.resolve()
    root.mkdir()
    ensure_project_storage(root, __version__)
    settings = AppSettings(
        review_network_lookup_enabled=False,
        columns=1, layout_columns_policy="fixed", column_width=2000,
        start_y=100, bottom_y=3000, manual_x=80,
        character_height=160, row_padding=10, ordinary_auto_layout=False,
        ocr_engine="tesseract", ocr_language="eng", tesseract_language="eng",
        ocr_replace=False, layout_scale_enabled=False,
    )
    settings.to_json(settings_path(root))
    size = (2400, 3200)
    pages = [root / f"large-{i:03d}.png" for i in range(12)]
    marker = (100, 300)
    for i, page in enumerate(pages):
        with closing(Image.new("RGB", size, "white")) as image:
            image.putpixel((0, 0), (i, 99, 150))
            image.save(page, dpi=(300, 300))
        assert write_pdic(pdic_path(page), [Entry(f"large-{i:03d}", *marker)],
                          size[0], (page.stem, "@", "@"))

    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "high-resolution-fixtures")
    start = time.perf_counter()
    app._load_project(root)
    pump(lambda: app.current_page == pages[0] and app.image is not None,
         "large project open")
    open_seconds = time.perf_counter() - start
    assert app.image.size == size and len(app.entries) == 1
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "high-resolution-open")
    timings = []
    for i in list(range(1, len(pages))) + list(range(len(pages) - 2, -1, -1)):
        start = time.perf_counter()
        assert app._request_page_load(i)
        pump(lambda: app.current_page == pages[i] and app._pending_page_index is None,
             f"large page {i}")
        timings.append(time.perf_counter() - start)
        assert app.image.size == size
        assert app.image.getpixel((0, 0)) == (i, 99, 150)
        assert [(entry.word, entry.x, entry.y) for entry in app.entries] == [
            (f"large-{i:03d}", *marker)
        ]

    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "high-resolution-sequential")

    # Burst navigation without pumping Tk: obsolete requests must not publish
    # over the final selection. Then return to the OCR fixture page.
    burst_start = time.perf_counter()
    burst = [1, 7, 3, 11, 2, 9, 4, 10, 5, 8, 6, 11]
    for index in burst:
        assert app._request_page_load(index)
    pump(lambda: app.current_page == pages[burst[-1]] and app._pending_page_index is None
         and not app._ui_worker_key_active("page-load"), "rapid high-resolution navigation")
    burst_seconds = time.perf_counter() - burst_start
    assert app.image.getpixel((0, 0)) == (burst[-1], 99, 150)
    assert [entry.word for entry in app.entries] == [f"large-{burst[-1]:03d}"]
    assert app._request_page_load(0)
    pump(lambda: app.current_page == pages[0] and app._pending_page_index is None,
         "return after rapid navigation")
    print("[installed-wheel] high-resolution rapid navigation final ownership: PASS", flush=True)
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "high-resolution-navigation")

    # Complete the fixture only after resolving the actual application's
    # effective source-pixel crop. The production OCR and crop functions
    # below use the same settings; no OCR engine or file writer is mocked.
    def fixture_crop_box():
        # These are test-owned full-size pixel buffers, not live application
        # state. Do not hold them across OCR/review/crop memory measurements.
        source, effective, analysis, geometry = processing_core._page_geometry_context(
            app.image, app.settings, 0
        )
        try:
            return processing_core.line_box(app.entries[0], geometry, source, effective)
        finally:
            for owned in {id(im): im for im in (source, analysis)
                          if im is not app.image}.values():
                owned.close()

    box = fixture_crop_box()
    assert box[2] - box[0] >= 1000 and box[3] - box[1] >= 150, box
    expected = "Picture Capture 123"
    font = _fixture_font(72)
    with closing(Image.open(pages[0])) as original:
        fixture = original.convert("RGB")
    with closing(fixture):
        ImageDraw.Draw(fixture).text((box[0] + 55, box[1] + 35), expected, font=font, fill="black")
        fixture.save(pages[0], dpi=(300, 300))
    assert app.load_page(0, skip_current_save=True) is not False
    hashes = [hashlib.sha256(page.read_bytes()).hexdigest() for page in pages]
    assert app.settings.ocr_engine == "tesseract"
    start = time.perf_counter()
    app.ocr_current()
    assert app._batch_active, app.status_var.get()
    pump(lambda: not app._batch_active and not app._batch_finishing, "native current-page OCR")
    ocr_seconds = time.perf_counter() - start
    assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(pages[0]))] == [
        (expected, *marker)
    ], app.status_var.get()
    assert [e.word for e in app.entries] == [expected]
    assert import_ocred(qt_root(root) / f"{pages[0].stem}.OCRed") == [expected]
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "high-resolution-current-ocr")

    # Real modeless proofreading editor, followed by the actual text-export
    # action. It must commit visible edits first, not serialize stale OCR.
    app.autosave_var.set(False)
    app.toggle_autosave()
    app.open_review()
    review = app.review_window
    assert review is not None
    pump(lambda: review._rendered_page_stem == pages[0].stem
         and len(review.vars) == len(review.simplified_vars) == 1,
         "render OCR result for proofreading")
    assert review.vars[0].get() == expected
    corrected = "Picture Capture 123 revised"
    simplified = "人工校对"
    review.vars[0].set(corrected)
    review.simplified_vars[0].set(simplified)
    app.export_text()
    assert import_ocred(qt_root(root) / f"{pages[0].stem}.OCRed") == [corrected]
    assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(pages[0]))] == [(corrected, *marker)]
    record = read_records(simplified_review_path_for_image(pages[0]))[entry_key(*marker)]
    assert record["source_word"] == corrected and record["text"] == simplified and record["manual"]
    _close_smoke_review(app, pump, review, "close saved proofreading window")
    assert app._request_page_load(1)
    pump(lambda: app.current_page == pages[1] and app._pending_page_index is None,
         "leave corrected page")
    assert app._request_page_load(0)
    pump(lambda: app.current_page == pages[0] and app._pending_page_index is None,
         "reopen corrected page")
    assert [e.word for e in app.entries] == [corrected]
    print("[installed-wheel] real OCR -> proofreading -> PDIC/simplified/OCRed -> reopen: PASS", flush=True)
    if cycle_id is not None:
        _endurance_phase_sample(app, cycle_id, "high-resolution-review")

    start = time.perf_counter()
    app.split_lines_current()
    assert app._batch_active, app.status_var.get()
    pump(lambda: not app._batch_active and not app._batch_finishing, "native crop export")
    crop_seconds = time.perf_counter() - start
    output = qt_root(root) / "PSW"
    png = output / f"{pages[0].stem}_SW_000.png"
    assert (output / f"{pages[0].stem}.PSWords").read_text(encoding="utf-8").splitlines() == [png.name]
    final_box = fixture_crop_box()
    # The expected crop is taken from the same normalized current source,
    # not a second retained full-resolution test image.
    from contextlib import ExitStack
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    with ExitStack() as stack:
        source = normalize_page_rgb(app.image)
        stack.callback(source.close)
        expected_pixels = source.crop(final_box)
        stack.callback(expected_pixels.close)
        exported = stack.enter_context(closing(Image.open(png)))
        actual = exported.convert("RGB")
        stack.callback(actual.close)
        expected_rgb = expected_pixels.convert("RGB")
        stack.callback(expected_rgb.close)
        difference = ImageChops.difference(actual, expected_rgb)
        stack.callback(difference.close)
        assert difference.getbbox() is None
    assert [hashlib.sha256(page.read_bytes()).hexdigest() for page in pages] == hashes
    print("[installed-wheel] large scans native current OCR + PDIC/OCRed + pixel-exact crop export: PASS", flush=True)
    return {
        "pages": len(pages), "dimensions": list(size), "navigation_count": len(timings),
        "rapid_navigation_requests": len(burst),
        "rapid_navigation_seconds": round(burst_seconds, 4),
        "open_seconds": round(open_seconds, 4),
        "navigation_p50_seconds": round(statistics.median(timings), 4),
        "navigation_p95_seconds": round(sorted(timings)[int(.95 * (len(timings) - 1))], 4),
        "native_current_ocr_seconds": round(ocr_seconds, 4),
        "crop_export_seconds": round(crop_seconds, 4),
        "proofreading_and_text_export": True,
        "source_images_unchanged": True,
    }


def _endurance_memory_report(samples: list[int]) -> dict:
    """Compare settled post-cycle RSS, ignoring the first two warm-up cycles."""
    if len(samples) < 8:
        raise RuntimeError("endurance requires at least eight complete production cycles")
    if any(not isinstance(sample, int) or sample <= 0 for sample in samples):
        raise RuntimeError("endurance RSS measurements are missing or invalid")
    baseline = statistics.median(samples[2:5])
    tail = statistics.median(samples[-3:])
    budget = max(128 * 1024**2, int(baseline * 0.25))
    if tail > baseline + budget:
        raise RuntimeError(
            f"endurance sustained RSS growth: {tail-baseline:.0f} bytes > {budget} bytes"
        )
    return {"baseline_rss_bytes": int(baseline), "tail_rss_bytes": int(tail),
            "growth_budget_bytes": budget, "rss_growth_bytes": int(tail - baseline)}


def _large_image_owner_summary(obj, snapshot) -> dict:
    """Bounded, content-free owner hints for synthetic fixture diagnostics.

    Record only types, sizes, Python identifiers and function names. Never
    retain objects, dump locals/reprs, or force GC to change the result.
    gc.get_referrers can include unreachable cycles, not just live roots.
    """
    import gc
    import types
    import sys

    hints = []
    for owner in gc.get_referrers(obj):
        if owner is snapshot or owner is sys._getframe():
            continue
        if isinstance(owner, types.FrameType):
            hint = {"kind": "frame", "function": owner.f_code.co_name,
                    "module_file": Path(owner.f_code.co_filename).name}
        elif type(owner) is dict:
            # Snapshot dict items in one operation: a background thread may
            # mutate a live cache while this diagnostic is running.
            names = [key for key, value in tuple(owner.items())
                     if value is obj and isinstance(key, str) and key.isidentifier()][:8]
            # An owner's __dict__ may be referred to by a class instance.
            # A materialized frame-local dictionary can instead have a frame.
            parents = []
            for parent in gc.get_referrers(owner):
                if parent is snapshot:
                    continue
                if isinstance(parent, types.FrameType):
                    parents.append("frame:" + parent.f_code.co_name)
                elif getattr(type(parent), "__module__", "").startswith("picture_capture"):
                    parents.append(type(parent).__name__)
                if len(parents) >= 6:
                    break
            hint = {"kind": "dict", "fields": names, "parents": parents}
        elif isinstance(owner, types.CellType):
            functions = []
            for closure in gc.get_referrers(owner):
                if type(closure) is not tuple or closure is snapshot:
                    continue
                for function in gc.get_referrers(closure):
                    if isinstance(function, types.FunctionType) and function.__closure__ is closure:
                        functions.append(function.__qualname__)
                    if len(functions) >= 6:
                        break
                if len(functions) >= 6:
                    break
            hint = {"kind": "closure-cell", "functions": functions}
        else:
            hint = {"kind": type(owner).__name__}
        if hint not in hints:
            hints.append(hint)
        if len(hints) >= 8:
            break
    return {"size": list(obj.size), "mode": obj.mode,
            "image_type": type(obj).__name__, "owners": hints}


def _parse_native_malloc_info(xml: bytes) -> dict:
    """Read aggregate glibc totals once, not the duplicated per-arena rows."""
    from xml.etree import ElementTree

    root = ElementTree.fromstring(xml)
    if root.tag != "malloc":
        raise ValueError("unexpected allocator XML")
    def size(tag, kind):
        node = root.find(f"./{tag}[@type='{kind}']")
        if node is None:
            raise ValueError(f"missing allocator total: {tag}/{kind}")
        return int(node.attrib["size"])
    current = size("system", "current")
    # glibc 2.43 removed fastbins and both heap-level and aggregate fast
    # totals from malloc_info. Do not confuse that schema with an incomplete
    # older report that still contains per-heap fast totals.
    fast = root.find("./total[@type='fast']")
    if fast is None and root.find("./heap/total[@type='fast']") is not None:
        raise ValueError("missing allocator total: total/fast")
    free = (0 if fast is None else int(fast.attrib["size"])) + size("total", "rest")
    mapped = size("total", "mmap")
    return {
        "native_malloc_arena_count": len(root.findall("./heap")),
        "native_malloc_arena_bytes": current,
        "native_malloc_free_bytes": free,
        "native_malloc_mmap_bytes": mapped,
        # Approximate non-free bytes, including allocator overhead. This is
        # not total process RSS and does not cover other native allocators.
        "native_malloc_nonfree_estimate_bytes": max(0, current - free) + mapped,
    }


def _native_malloc_xml_snapshot(libc) -> dict:
    """Use one libc handle for allocating, writing and freeing the stream."""
    import ctypes
    open_stream = libc.open_memstream
    malloc_info = libc.malloc_info
    close_stream = libc.fclose
    free_buffer = libc.free
    open_stream.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_size_t)]
    open_stream.restype = ctypes.c_void_p
    malloc_info.argtypes = [ctypes.c_int, ctypes.c_void_p]
    malloc_info.restype = ctypes.c_int
    close_stream.argtypes = [ctypes.c_void_p]
    close_stream.restype = ctypes.c_int
    free_buffer.argtypes = [ctypes.c_void_p]
    free_buffer.restype = None
    pointer = ctypes.c_void_p()
    length = ctypes.c_size_t()
    stream = open_stream(ctypes.byref(pointer), ctypes.byref(length))
    if not stream:
        raise OSError("open_memstream failed")
    try:
        try:
            status = malloc_info(0, stream)
        finally:
            close_status = close_stream(stream)
        if status != 0 or close_status != 0 or not pointer.value:
            raise OSError("malloc_info stream failed")
        return _parse_native_malloc_info(ctypes.string_at(pointer, length.value))
    finally:
        if pointer.value:
            free_buffer(pointer)



def _native_malloc_snapshot() -> dict:
    """Read-only glibc accounting; report missing measurements explicitly.

    Prefer aggregate malloc_info XML. mallinfo2 is a separately labelled
    fallback (no arena count), not a zero-filled substitute for failed XML.
    """
    if not sys.platform.startswith("linux"):
        return {}
    import ctypes
    from xml.etree.ElementTree import ParseError

    try:
        # Resolve glibc directly rather than depending on process-global
        # symbol visibility or allocator interposition in the Python build.
        libc = ctypes.CDLL("libc.so.6")
    except OSError:
        return {"native_malloc_status": "unavailable", "native_malloc_error": "libc"}
    try:
        result = _native_malloc_xml_snapshot(libc)
        return {"native_malloc_status": "ok", "native_malloc_method": "malloc_info", **result}
    except (AttributeError, OSError, ValueError, KeyError, ParseError) as exc:
        reason = type(exc).__name__
        # Keep the precise schema failure visible instead of logging only
        # ValueError for every run on a different glibc version.
        reason_detail = str(exc)[:160]

    class MallInfo2(ctypes.Structure):
        _fields_ = [(name, ctypes.c_size_t) for name in (
            "arena", "ordblks", "smblks", "hblks", "hblkhd",
            "usmblks", "fsmblks", "uordblks", "fordblks", "keepcost",
        )]

    try:
        query = libc.mallinfo2
        query.argtypes = []
        query.restype = MallInfo2
        info = query()
        return {
            "native_malloc_status": "ok", "native_malloc_method": "mallinfo2",
            "native_malloc_xml_error": reason,
            "native_malloc_xml_error_detail": reason_detail,
            "native_malloc_arena_bytes": int(info.arena),
            "native_malloc_free_bytes": int(info.fordblks),
            "native_malloc_mmap_bytes": int(info.hblkhd),
            "native_malloc_nonfree_estimate_bytes": int(info.uordblks + info.hblkhd),
        }
    except (AttributeError, OSError, ValueError) as exc:
        return {"native_malloc_status": "unavailable",
                "native_malloc_xml_error": reason,
                "native_malloc_xml_error_detail": reason_detail,
                "native_malloc_error": type(exc).__name__}


def _endurance_thread_hints() -> list[dict]:
    """Bounded Python thread stacks, without locals, paths or retained frames."""
    import sys
    import threading

    frames = sys._current_frames()
    hints = []
    try:
        for thread in threading.enumerate():
            if thread is threading.main_thread():
                continue
            if len(hints) >= 16:
                break
            frame = frames.get(thread.ident)
            stack = []
            while frame is not None and len(stack) < 12:
                stack.append({"module": frame.f_globals.get("__name__", ""),
                              "function": frame.f_code.co_name})
                frame = frame.f_back
            hints.append({"name": thread.name, "native_id": thread.native_id,
                          "daemon": thread.daemon, "stack": stack})
    finally:
        frames.clear()
    return hints


def _endurance_python_owner_counts(snapshot) -> dict:
    """Count selected GC-tracked owners without retaining instances or collecting."""
    counts = dict(project_states=0, review_windows=0, entry_models=0,
                  app_instances=0, tk_objects=0, tkinter_fonts=0,
                  tkinter_variables=0, image_tk_objects=0, futures=0,
                  thread_objects=0, queue_objects=0, picture_capture_objects=0)
    for obj in snapshot:
        cls = type(obj)
        module, name = cls.__module__, cls.__name__
        if not isinstance(module, str):
            continue
        if module.startswith("picture_capture."):
            counts["picture_capture_objects"] += 1
            if name == "ProjectState":
                counts["project_states"] += 1
            elif name == "ReviewWindow":
                counts["review_windows"] += 1
            elif name == "Entry":
                counts["entry_models"] += 1
            elif name == "PictureCaptureApp":
                counts["app_instances"] += 1
        elif module == "tkinter" or module.startswith("tkinter."):
            counts["tk_objects"] += 1
            if module == "tkinter.font" and name == "Font":
                counts["tkinter_fonts"] += 1
            if name in {"Variable", "StringVar", "IntVar", "BooleanVar", "DoubleVar"}:
                counts["tkinter_variables"] += 1
        elif module == "PIL.ImageTk":
            counts["image_tk_objects"] += 1
        elif module == "concurrent.futures._base" and name == "Future":
            counts["futures"] += 1
        elif module == "threading" and name == "Thread":
            counts["thread_objects"] += 1
        elif module == "queue" and name in {"Queue", "PriorityQueue", "LifoQueue"}:
            counts["queue_objects"] += 1
    return {"python_gc_tracked_objects": len(snapshot), "python_owner_counts": counts}


def _endurance_phase_sample(app, cycle_id: int, phase: str) -> None:
    """Attribute growth without forcing GC or altering the production workload."""
    import gc
    import threading
    from PIL import Image

    rss, peak = _process_memory_bytes()
    sample = {"cycle": cycle_id, "phase": phase, "rss_bytes": rss,
              "peak_rss_bytes": peak, "threads": threading.active_count()}
    if sample["threads"] > 1:
        sample["python_thread_hints"] = _endurance_thread_hints()
    # Track live decoded Pillow objects without invoking collection, trimming
    # arenas or altering any production cache. These are logical pixel sizes,
    # not actual native allocation/RSS accounting.
    decoded = pixel_bytes = large = 0
    # Restrict ownership walks to selected checkpoints, bounded to 12
    # largest-class buffers. Snapshot is excluded from the referrer hints.
    owner_hints = []
    inspect_owners = phase in {"settled", "large-review-closed",
                              "large-after-batch-crop-before-verify",
                              "large-after-pixel-verification"}
    snapshot = gc.get_objects()
    # Reuse the existing observation snapshot at settled owner boundaries.
    # Counts are diagnostic only, not a replacement for the RSS gate.
    if phase in {"settled", "diagnostic-settled", "large-review-closed"}:
        sample.update(_endurance_python_owner_counts(snapshot))
        sample["python_allocated_blocks"] = sys.getallocatedblocks()
        sample["python_gc_generation_counts"] = list(gc.get_count())
    for obj in snapshot:
        if not isinstance(obj, Image.Image):
            continue
        # Pillow's public im property raises the stored exception of a
        # closed image (DeferredError), attaching this measurement frame
        # and its workload caller to that image. Inspect the backing state
        # without raising it or decoding lazy images. This is diagnostic
        # only and uses the Pillow state covered by the locked-wheel tests.
        core = getattr(obj, "_im", None)
        if core is None or isinstance(core, Image.DeferredError):
            continue
        try:
            size = obj.width * obj.height * len(obj.getbands())
        except (ValueError, AttributeError, AssertionError):
            continue
        finally:
            del core
        decoded += 1
        pixel_bytes += size
        large += int(size >= 1024**2)
        if inspect_owners and size >= 1024**2 and len(owner_hints) < 12:
            owner_hints.append(_large_image_owner_summary(obj, snapshot))
    del snapshot
    if inspect_owners:
        sample["large_image_owner_hints"] = owner_hints
    sample.update(pillow_decoded_objects=decoded,
                  pillow_logical_pixel_bytes=pixel_bytes,
                  pillow_large_objects=large)
    # Linux smaps distinguishes anonymous/private growth from shared pages.
    # Leave these diagnostics absent on platforms without procfs.
    try:
        rollup = Path("/proc/self/smaps_rollup").read_text(encoding="ascii")
        for line in rollup.splitlines():
            key, sep, value = line.partition(":")
            if sep and key in {"Pss", "Private_Dirty", "Anonymous"}:
                sample["smaps_" + key.lower() + "_bytes"] = int(value.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    if phase in {"start", "settled", "large-review-closed",
                 "large-after-batch-crop-before-verify", "large-after-pixel-verification",
                 "diagnostic-start", "diagnostic-settled",
                 "high-resolution-fixtures", "high-resolution-open",
                 "high-resolution-sequential", "high-resolution-navigation",
                 "high-resolution-current-ocr", "high-resolution-review",
                 "high-resolution", "large-project-crop", "thousand-page-index",
                 "batch-native-ocr", "batch-ocr-fixtures", "batch-ocr-open",
                 "batch-ocr-completed", "batch-ocr-reopened",
                 "large-fixtures", "large-open", "large-traversal",
                 "large-before-review", "large-review-open",
                 "large-review-navigated", "large-before-batch-crop"}:
        sample.update(_native_malloc_snapshot())
    for key, command in (("tk_images", ("image", "names")),
                         ("tcl_commands", ("info", "commands")),
                         ("tk_pending_after", ("after", "info"))):
        sample[key] = len(app.tk.splitlist(app.tk.call(*command)))
    print("[production-endurance-phase] " + json.dumps(sample, sort_keys=True), flush=True)


def _settle_control_project(app, pump, root, pages, hashes, *, label: str) -> None:
    """Shared control-project integrity and settled ownership assertions."""
    import hashlib
    from picture_capture.io.formats import pdic_path, read_pdic

    app._load_project(root)
    pump(lambda: app.current_page == pages[0] and app.image is not None,
         f"{label} return to control project")
    pump(lambda: not app._ui_worker_key_active("page-load")
         and not app._ui_worker_key_active("project-load")
         and app._page_meta_job is None, f"{label} settled control project")
    assert [entry.word for entry in app.entries] == ["edited-installed-wheel"]
    assert [entry.word for entry in read_pdic(pdic_path(pages[0]))] == ["edited-installed-wheel"]
    assert [hashlib.sha256(page.read_bytes()).hexdigest() for page in pages] == hashes
    assert not app._batch_active and not app._batch_finishing
    assert app._batch_reload_required_page is None and app.review_window is None


def _exercise_high_resolution_diagnostic(app, pump, root, pages, hashes, cycles: int) -> dict:
    """Quick attribution run in the real installed app, not a release gate.

    Repeat only the suspect high-resolution operation group in one persistent
    process. Use the existing full-fidelity fixture and freshness assertions.
    Do not force GC, trim arenas, restart the UI or replace the two-hour gate.
    """
    import shutil

    samples = []
    for cycle in range(1, cycles + 1):
        directory = Path.cwd() / f"high-resolution-diagnostic-{cycle:04d}"
        _endurance_phase_sample(app, cycle, "diagnostic-start")
        high = _exercise_high_resolution(app, pump, directory, cycle_id=cycle)
        _settle_control_project(app, pump, root, pages, hashes, label="diagnostic")
        shutil.rmtree(directory)
        _endurance_phase_sample(app, cycle, "diagnostic-settled")
        rss, peak = _process_memory_bytes()
        if rss <= 0 or peak <= 0:
            raise RuntimeError("high-resolution diagnostic RSS measurement failed")
        sample = {"cycle": cycle, "rss_bytes": rss, "peak_rss_bytes": peak,
                  "navigation_count": high["navigation_count"],
                  "navigation_p50_seconds": high["navigation_p50_seconds"]}
        samples.append(sample)
        print("[high-resolution-diagnostic-cycle] " + json.dumps(sample, sort_keys=True), flush=True)
    return {"cycles": samples, "rss_first_bytes": samples[0]["rss_bytes"],
            "rss_last_bytes": samples[-1]["rss_bytes"],
            "rss_delta_bytes": samples[-1]["rss_bytes"] - samples[0]["rss_bytes"]}


def _exercise_production_endurance(app, pump, module, root, pages, hashes, minutes: float,
                                   *, diagnostic_cycles: int = 0) -> dict:
    """Keep one installed-wheel Tk process alive under repeated real workloads."""
    import multiprocessing
    import shutil

    started = time.monotonic()
    cycles = []
    while (len(cycles) < diagnostic_cycles if diagnostic_cycles else
           (time.monotonic() - started < minutes * 60 or len(cycles) < 8)):
        cycle_id = len(cycles) + 1
        directory = Path.cwd() / f"endurance-{cycle_id:04d}"
        directory.mkdir()
        _endurance_phase_sample(app, cycle_id, "start")
        # These helpers exercise the same actual OCR, crop publication,
        # proofreading, navigation and disk-integrity checks as normal CI.
        print(f"[production-endurance] cycle={cycle_id} phase=high-resolution", flush=True)
        high = _exercise_high_resolution(app, pump, directory / "high", cycle_id=cycle_id)
        _endurance_phase_sample(app, cycle_id, "high-resolution")
        print(f"[production-endurance] cycle={cycle_id} phase=large-project-crop", flush=True)
        large = _exercise_large_project(
            app, pump, directory / "large", cycle_id=cycle_id,
            navigation_diagnostic=bool(diagnostic_cycles and cycle_id == 2),
            navigation_timing_diagnostic=bool(diagnostic_cycles and cycle_id in (1, diagnostic_cycles)),
        )
        _endurance_phase_sample(app, cycle_id, "large-project-crop")
        print(f"[production-endurance] cycle={cycle_id} phase=thousand-page-index", flush=True)
        index = _exercise_thousand_page_index(app, pump, directory / "index")
        _endurance_phase_sample(app, cycle_id, "thousand-page-index")
        print(f"[production-endurance] cycle={cycle_id} phase=batch-native-ocr", flush=True)
        ocr = _exercise_batch_native_ocr(app, pump, directory / "ocr", module, cycle_id=cycle_id)
        _endurance_phase_sample(app, cycle_id, "batch-native-ocr")
        print(f"[production-endurance] cycle={cycle_id} phase=settle-and-verify", flush=True)
        _settle_control_project(app, pump, root, pages, hashes, label="endurance")
        assert not multiprocessing.active_children(), "orphan crop worker after completed batch"
        # Only remove synthetic data after switching away; no user project
        # is ever selected or removed by this isolated temporary runtime.
        shutil.rmtree(directory)
        _endurance_phase_sample(app, cycle_id, "settled")
        rss, peak = _process_memory_bytes()
        if rss <= 0 or peak <= 0:
            raise RuntimeError("endurance process RSS sampling failed")
        cycle = {
            "cycle": cycle_id, "elapsed_seconds": round(time.monotonic() - started, 3),
            "rss_bytes": rss, "peak_rss_bytes": peak,
            "navigation_count": high["navigation_count"] + large["navigation_count"] + index["navigation_count"],
            "crop_images": large["parallel_crop_images"],
            "exact_ocr_texts": ocr["exact_texts"],
            "crop_seconds": large["parallel_crop_seconds"],
            "ocr_seconds": ocr["seconds"],
            "navigation_p50_seconds": large["navigation_p50_seconds"],
        }
        cycles.append(cycle)
        print("[production-endurance-cycle] " + json.dumps(cycle, sort_keys=True), flush=True)
    elapsed = time.monotonic() - started
    assert elapsed >= minutes * 60
    if diagnostic_cycles:
        # Same complete workload, fixed count, observation only. Never
        # label this as a passed two-hour production memory gate.
        samples = [c["rss_bytes"] for c in cycles]
        return {
            "diagnostic_only": True, "cycles": cycles,
            "elapsed_seconds": round(elapsed, 3),
            "rss_first_bytes": samples[0], "rss_last_bytes": samples[-1],
            "rss_delta_bytes": samples[-1] - samples[0],
        }
    return {
        "requested_minutes": minutes, "elapsed_seconds": round(elapsed, 3),
        "cycles": cycles, "total_crop_images": sum(c["crop_images"] for c in cycles),
        "total_exact_ocr_texts": sum(c["exact_ocr_texts"] for c in cycles),
        "total_navigation_count": sum(c["navigation_count"] for c in cycles),
        **_endurance_memory_report([c["rss_bytes"] for c in cycles]),
    }


def _exercise_native_ruler_reuse(app) -> None:
    """Check real Tcl item identity, ordering and rendered specification."""
    import tkinter as tk
    from types import SimpleNamespace
    from picture_capture.ui.controllers.canvas import (
        CanvasController, clear_canvas_for_redraw, discard_percentage_rulers,
    )

    def owner(canvas, scale, color, mode):
        return SimpleNamespace(
            canvas=canvas, image=SimpleNamespace(width=1000, height=2000),
            view_scale=scale, settings=SimpleNamespace(show_rulers=True, ruler_color=color),
            appearance_mode=mode,
        )

    def snapshot(canvas, ids):
        return [(canvas.type(i), canvas.coords(i), canvas.gettags(i),
                 canvas.itemcget(i, "fill")) for i in ids]

    first, second = tk.Canvas(app), tk.Canvas(app)
    tags = "ruler-margin||measurement-ruler"
    try:
        state = owner(first, 1.0, "#1976d2", "light")
        controller = CanvasController(state)
        controller.draw_percentage_rulers()
        ids = first.find_withtag(tags)
        assert len(ids) == 887
        clear_canvas_for_redraw(state)
        page = first.create_rectangle(0, 0, 50, 50, tags=("page",))
        controller.draw_percentage_rulers()
        assert first.find_all() == (page, *ids)
        state.view_scale = 0.5
        state.settings.ruler_color = "#123456"
        state.appearance_mode = "dark"
        controller.draw_percentage_rulers()
        assert first.find_withtag(tags) == ids
        fresh = owner(second, 0.5, "#123456", "dark")
        CanvasController(fresh).draw_percentage_rulers()
        assert snapshot(first, ids) == snapshot(second, second.find_withtag(tags))
        # Independently change just the ruler and margin colors; compare to
        # a fresh native draw on each transition without recreating the first layer.
        state.settings.ruler_color = "#456789"
        controller.draw_percentage_rulers()
        fresh.settings.ruler_color = state.settings.ruler_color
        discard_percentage_rulers(fresh)
        CanvasController(fresh).draw_percentage_rulers()
        assert first.find_withtag(tags) == ids
        assert snapshot(first, ids) == snapshot(second, second.find_withtag(tags))
        state.appearance_mode = "light"
        controller.draw_percentage_rulers()
        fresh.appearance_mode = state.appearance_mode
        discard_percentage_rulers(fresh)
        CanvasController(fresh).draw_percentage_rulers()
        assert first.find_withtag(tags) == ids
        assert snapshot(first, ids) == snapshot(second, second.find_withtag(tags))
        discard_percentage_rulers(state)
        assert first.find_all() == (page,)
    finally:
        first.destroy()
        second.destroy()
    print("[installed-wheel] native ruler identity and repaint parity: PASS", flush=True)


def _exercise_gray_navigation_reuse(app, pump, directory: Path) -> dict:
    """Balanced installed-wheel diagnostic for main navigation with live Review.

    The optional adjacent prefetch is disabled identically in both cases to
    isolate the new content-proven single-page handoff. No production decoder,
    crop algorithm, source verification, or durable writer is mocked.
    """
    import hashlib
    from unittest.mock import patch
    from PIL import Image, ImageDraw
    from picture_capture import __version__
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path
    from picture_capture.ui.controllers import page as page_owner
    from picture_capture.ui import review_workspace_workflow as review_owner
    from picture_capture.ui.startup_review_seed import StartupReviewSeed

    root = directory.resolve()
    root.mkdir()
    ensure_project_storage(root, __version__)
    size = (3840, 5500)
    AppSettings(
        review_network_lookup_enabled=False, review_zoom_percent=50.0,
        columns=1, layout_columns_policy="fixed", column_width=3400,
        start_y=100, bottom_y=5300, manual_x=80, character_height=100,
        row_padding=12, ordinary_auto_layout=False, layout_scale_enabled=False,
        follow_column_deformation=False, profile_header_mode="none",
        profile_footer_mode="none", ocr_language="eng",
    ).to_json(settings_path(root))
    pages = [root / f"gray-{i:03d}.png" for i in range(4)]
    def expected(index):
        return [(f"gray-{index:03d}-{j:02d}", 80, 180 + 150*j) for j in range(32)]
    for i, page in enumerate(pages):
        with Image.new("P", size, 0) as scan:
            scan.putpalette([255, 255, 255, 10+i*8, 10+i*8, 10+i*8])
            draw = ImageDraw.Draw(scan)
            for _, x, y in expected(i):
                draw.rectangle((x, y+8, x+120+i*5, y+48), fill=1)
                draw.rectangle((x+450, y+8, x+2300, y+20), fill=1)
            scan.save(page, transparency=0, dpi=(300, 300))
        assert write_pdic(pdic_path(page), [Entry(*row) for row in expected(i)],
                          size[0], (page.stem, "@", "@"))
    source_hashes = [hashlib.sha256(page.read_bytes()).hexdigest() for page in pages]

    app._load_project(root)
    pump(lambda: app.current_page == pages[0] and app.image is not None,
         "indexed gray project open")
    app.autosave_var.set(False)
    app.toggle_autosave()
    app.open_review()
    review = app.review_window
    assert review is not None
    def await_rows(index):
        pump(lambda: app.current_page == pages[index]
             and review._rendered_page_stem == pages[index].stem
             and len(review.vars) == len(expected(index))
             and len(review._review_display_crops) == len(expected(index))
             and getattr(review, "_review_render_cancel", None) is None,
             f"gray navigation review page {index}")
        assert [var.get() for var in review.vars] == [row[0] for row in expected(index)]
        assert [(e.word, e.x, e.y) for e in app.entries] == expected(index)

    reference = {}
    records = []
    native_capture = page_owner.StartupScanCapture
    native_decode = review_owner.normalize_owned_decoder_rgb
    native_take = StartupReviewSeed.take
    counts = {"review_decodes": 0, "seed_hits": 0}
    def counted_decode(*args, **kwargs):
        counts["review_decodes"] += 1
        return native_decode(*args, **kwargs)
    def counted_take(seed, *args, **kwargs):
        result = native_take(seed, *args, **kwargs)
        if result is not None:
            counts["seed_hits"] += 1
        return result
    with patch.object(review, "_schedule_adjacent_preload", lambda *a, **kw: None):
        await_rows(0)
        def prefetch_idle():
            with review._prefetch_lock:
                return not review._prefetch_inflight
        pump(prefetch_idle, "gray fixture initial prefetch settled")
        for enabled in (False, True, True, False):
            def capture(*args, **kwargs):
                if not enabled:
                    kwargs["enabled"] = False
                return native_capture(*args, **kwargs)
            counts.update(review_decodes=0, seed_hits=0)
            times = []
            with (patch.object(page_owner, "StartupScanCapture", capture),
                  patch.object(review_owner, "normalize_owned_decoder_rgb", counted_decode),
                  patch.object(StartupReviewSeed, "take", counted_take)):
                for index in (1, 2, 3, 0):
                    start = time.perf_counter()
                    assert app._request_page_load(index)
                    await_rows(index)
                    times.append(time.perf_counter() - start)
                    # Verify output outside the timed interval. The complete
                    # source digest is checked again by the actual renderer.
                    digest = hashlib.sha256()
                    for crop in review._review_display_crops:
                        digest.update(repr((crop.mode, crop.size)).encode("ascii"))
                        digest.update(crop.tobytes())
                    signature = (digest.hexdigest(), tuple(expected(index)))
                    assert reference.setdefault(index, signature) == signature
            assert counts["seed_hits"] == (len(times) if enabled else 0), counts
            assert counts["review_decodes"] >= (0 if enabled else len(times)), counts
            records.append({"reuse": enabled, "seconds": times, **counts})
    # Exercise the ReviewWindow's own cache-miss navigation. The held
    # delivery makes the asynchronous boundary deterministic; no performance
    # claim is based on the artificial delay.
    from threading import Event
    entered, release = Event(), Event()
    native_normalize = page_owner.normalize_owned_decoder_rgb
    def held_normalize(*args, **kwargs):
        entered.set()
        if not release.wait(10):
            raise RuntimeError("diagnostic did not release page decode")
        return native_normalize(*args, **kwargs)
    with (patch.object(review, "_schedule_adjacent_preload", lambda *a, **kw: None),
          patch.object(review, "_take_prefetched_page", lambda *_: None),
          patch.object(page_owner, "normalize_owned_decoder_rgb", held_normalize)):
        try:
            review.change_page(1)
            assert app.current_page == pages[0] and app._pending_page_index == 1
            pump(entered.is_set, "review cache-miss decoder entered")
            # Tk remains responsive, and edits after dispatch still belong
            # to the old page. The normal commit must save them again.
            heartbeat = []
            app.after(0, lambda: heartbeat.append(True))
            pump(lambda: bool(heartbeat), "Tk heartbeat during held scan load")
            changed = "edited-during-review-navigation"
            review.vars[0].set(changed)
            assert app.current_page == pages[0]
        finally:
            release.set()
        await_rows(1)
    assert read_pdic(pdic_path(pages[0]))[0].word == changed
    # Return and restore the fixture through the real review writer.
    review.change_page(-1)
    pump(lambda: app.current_page == pages[0]
         and review._rendered_page_stem == pages[0].stem
         and len(review.vars) == len(expected(0))
         and review.vars[0].get() == changed,
         "reopen saved in-flight edit")
    review.vars[0].set(expected(0)[0][0])
    assert review.save(redraw_main=False) is not False
    _close_smoke_review(app, pump, review, "close indexed gray proofreading")
    assert [hashlib.sha256(page.read_bytes()).hexdigest() for page in pages] == source_hashes
    for i, page in enumerate(pages):
        assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(page))] == expected(i)
    summary = {}
    for enabled in (False, True):
        selected = [row for row in records if row["reuse"] == enabled]
        summary["reuse" if enabled else "baseline"] = {
            "navigation_p50_seconds": statistics.median(t for row in selected for t in row["seconds"]),
            "review_decodes": sum(row["review_decodes"] for row in selected),
            "seed_hits": sum(row["seed_hits"] for row in selected),
        }
    return {"synthetic": True, "dimensions": list(size), "pages": len(pages),
            "adjacent_prefetch": "disabled_in_both_cases", "exact_crop_parity": True,
            "source_images_unchanged": True, "review_cache_miss_tk_heartbeat": True,
            "inflight_review_edit_saved": True, "summary": summary, "trials": records}


def _exercise_pc_bench_seeded_text(executable, directory: Path) -> dict:
    """Native text-pilot contract with independently specified marker locations.

    The ordinary geometry detector has its own production parity test. Here
    seed two known markers to isolate actual crop/recognition/identity and
    producer/evaluator wiring from detector accuracy or Layout role changes.
    No project or persisted PDIC is opened, and no remote OCR is permitted.
    """
    from collections import Counter
    from dataclasses import replace
    from hashlib import sha256
    import runpy
    from types import SimpleNamespace
    from PIL import Image, ImageDraw
    from picture_capture.bootstrap.core import build_core_services
    from picture_capture.models import AppSettings, Entry
    from picture_capture.quality.pc_bench import (
        MANIFEST_SCHEMA, TRUTH_SCHEMA, evaluate, produce_predictions,
    )

    processing = build_core_services().processing
    adapter = runpy.run_path(str(Path(__file__).with_name("pc_bench_detect.py")))
    settings = AppSettings(
        detection_method="left_edge", columns=1, layout_columns_policy="fixed",
        manual_x=80, column_width=1440, gutter=0, start_y=100, bottom_y=2100,
        character_height=160, row_padding=10, entry_regular_crop_height=160,
        crop_width_percent=100, ordinary_auto_layout=False, layout_scale_enabled=False,
        profile_header_mode="none", profile_footer_mode="none",
        profile_page_pair_mode="same", ocr_language="eng", tesseract_language="eng",
        ocr_executable=str(executable), ocr_engine="tesseract", ocr_replace=False,
        paddle_use_paddleocr=False, paddle_compare_tesseract=True,
        paddle_tesseract_rescue=False, paddle_enable_lens=False, paddle_lens_mode="off",
        review_network_lookup_enabled=False, layout_mask_illustrations=False,
        layout_mask_illustrations_use_existing=False,
    )
    known = [(80, 300, "dictionary"), (80, 1000, "capture")]
    directory.mkdir()
    scan = directory / "synthetic.png"
    with Image.new("RGB", (1600, 2200), "white") as image:
        draw = ImageDraw.Draw(image)
        font = _fixture_font(60)
        for x, y, word in known:
            draw.text((x + 40, y + 20), word, font=font, fill="black")
        del draw
        image.save(scan, dpi=(300, 300))
    source = sha256(scan.read_bytes()).hexdigest()

    def geometry_for(image, local):
        owned_source, _effective, analysis, geometry = processing._page_geometry_context(image, local, 0)
        for item in {id(p): p for p in (owned_source, analysis) if p is not image}.values():
            item.close()
        return geometry

    with Image.open(scan) as image:
        geometry = geometry_for(image, replace(settings))
    truth_rows = [dict(column=int(processing.column_index_for_click(x, geometry, y)),
                       v=int(geometry.source_to_canonical(x, y)[1]), text=word)
                  for x, y, word in known]
    truth_path = directory / "truth.json"
    truth_path.write_text(json.dumps(dict(schema=TRUTH_SCHEMA, source_sha256=source,
        annotation_status="synthetic_contract", coordinate_space="canonical_column_v",
        entries=truth_rows)), encoding="utf-8")
    manifest = directory / "manifest.json"
    manifest.write_text(json.dumps(dict(schema=MANIFEST_SCHEMA, version="seeded-native-text-v1",
        dataset_kind="synthetic_contract", dictionaries=[dict(
            id="synthetic", split="test", license="generated", provenance="known fixture",
            language="eng", layout="horizontal", pages=[dict(
                id="page1", source_file=scan.name, source_sha256=source,
                truth_file=truth_path.name, truth_sha256=sha256(truth_path.read_bytes()).hexdigest())])])), encoding="utf-8")

    def seed_detector(image, local, **_kwargs):
        return [Entry("", x, y) for x, y, _ in known], geometry_for(image, local)

    proxy = SimpleNamespace(detect_entries=seed_detector,
        column_index_for_click=processing.column_index_for_click,
        ocr_existing_entry_words_from_markers=processing.ocr_existing_entry_words_from_markers)
    detect = adapter["ordinary_text_detector"](settings, proxy)
    # Smoke identity metadata is deliberately synthetic, not a published
    # benchmark run or a claim of verified source revision/model inventory.
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    prediction = produce_predictions(manifest, split="test", revision="0" * 40,
        config_sha256=sha256(b"seeded native contract").hexdigest(),
        model_sha256=sha256(b"installed native engine smoke").hexdigest(), detect=detect)
    page = prediction["pages"][0]
    assert page["status"] == "ok", page["status"]
    assert Counter((r["column"], r["v"], r["text"]) for r in page["entries"]) == Counter(
        (r["column"], r["v"], r["text"]) for r in truth_rows), page["entries"]
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
    predictions = directory / "predictions.json"
    predictions.write_text(json.dumps(prediction), encoding="utf-8")
    scores = evaluate(manifest, predictions, split="test", tolerance=0)["pooled"]
    assert scores["tp"] == 2 and scores["fp"] == scores["fn"] == scores["failed_pages"] == 0
    assert scores["exact_text"] == 2 and scores["end_to_end_cer"] == 0
    assert sha256(scan.read_bytes()).hexdigest() == source
    print("[installed-wheel] PC-Bench seeded native marker text: 2/2 exact, source unchanged", flush=True)
    return {"synthetic": True, "seeded_markers": 2, "exact_texts": 2,
            "native_production_enrichment": True, "source_unchanged": True,
            "detector_accuracy_measured": False}


def _run_installed(target: Path, *, gui_only: bool = False, endurance_minutes: float = 0,
                   high_resolution_cycles: int = 0, mixed_diagnostic_cycles: int = 0) -> None:
    import hashlib
    import shutil
    from tkinter import TclError
    from unittest.mock import patch

    import picture_capture
    from PIL import Image, ImageDraw
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.models import AppSettings, Entry
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.ocr_channel import OcrChannelSession
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    assert Path(picture_capture.__file__).resolve().is_relative_to(target.resolve()), (
        "smoke imported the checkout rather than the installed wheel"
    )
    root = (Path.cwd() / "synthetic-project").resolve()
    root.mkdir()
    ensure_project_storage(root, __version__)
    settings = AppSettings(review_network_lookup_enabled=False)
    settings.column_width = 500
    settings.to_json(settings_path(root))
    pages = []
    colors = []
    for i in range(40):
        page = root / f"page-{i:03d}.png"
        color = (i * 5, 240 - i * 3, 130)
        with Image.new("RGB", (640, 460), color) as image:
            image.save(page)
        assert write_pdic(pdic_path(page), [Entry(f"word-{i:03d}", 80, 76)],
                          640, (page.stem, "@", "@"))
        pages.append(page)
        colors.append(color)
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in pages]

    ocr_times = []
    pc_bench_seeded_text = None
    if not gui_only:
        executable = shutil.which("tesseract")
        assert executable, "native Tesseract is missing from PATH"
        languages = subprocess.run([executable, "--list-langs"], capture_output=True,
                                   text=True, check=True, timeout=30)
        assert "eng" in languages.stdout.splitlines(), languages.stdout
        # Real native Tesseract through the shipped channel, including TSV boxes.
        font = _fixture_font(70)
        expected = "Picture Capture 123"
        with Image.new("RGB", (1100, 220), "white") as crop:
            ImageDraw.Draw(crop).text((50, 35), expected, font=font, fill="black")
            session = OcrChannelSession(AppSettings(tesseract_language="eng", ocr_executable="tesseract"))
            for _ in range(3):
                begin = time.perf_counter()
                candidate = session.run_tesseract_records(crop, 7)
                ocr_times.append(time.perf_counter() - begin)
                assert not candidate.error, candidate.error
                assert candidate.text == expected, candidate.text
                assert len(candidate.records) == 3
                for record in candidate.records:
                    x1, y1, x2, y2 = record.box
                    assert 0 <= x1 < x2 <= crop.width and 0 <= y1 < y2 <= crop.height
                    assert 0 <= record.confidence <= 1
        print("[installed-wheel] native Tesseract channel: 3/3 exact matches", flush=True)
        pc_bench_seeded_text = _exercise_pc_bench_seeded_text(
            executable, Path.cwd() / "pc-bench-seeded-text",
        )
    
    else:
        print("[installed-wheel] native OCR not requested on this platform; GUI/runtime only", flush=True)

    module = build_application()
    app = module.PictureCaptureApp()
    callback_errors = []
    previous_unraisable = sys.unraisablehook

    def unraisable_failed(event):
        # A Tk destructor failure is not an ordinary callback exception.
        # Record it immediately instead of allowing a later navigation
        # timeout to obscure the first error. This hook is smoke-only.
        owner = getattr(event.object, "__module__", "")
        if owner in {"tkinter", "tkinter.font", "PIL.ImageTk"}:
            import threading
            callback_errors.append(
                f"Tk unraisable {owner}.{getattr(event.object, '__qualname__', '?')} "
                f"on {threading.current_thread().name}: {type(event.exc_value).__name__}"
            )
        previous_unraisable(event)

    def callback_failed(exc_type, exc, trace):
        callback_errors.append(f"{exc_type.__name__}: {exc}")

    def pump(predicate, description):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            app.update()
            assert not callback_errors, callback_errors
            if predicate():
                return
            time.sleep(0.01)
        raise RuntimeError(f"{description} timed out; status={app.status_var.get()!r}")

    def unexpected_dialog(*args, **kwargs):
        raise AssertionError(f"unexpected dialog: {args!r}")

    def unexpected_lexical_lookup(_word):
        # Workers catch lookup exceptions. Record the attempt for the main
        # smoke assertions and do not send even a synthetic word externally.
        callback_errors.append("installed-wheel fixture attempted internet dictionary lookup")
        return None

    timings = []
    high_resolution = None
    large_project = None
    thousand_page_index = None
    batch_native_ocr = None
    endurance = None
    high_resolution_diagnostic = None
    mixed_diagnostic = None
    try:
        app.report_callback_exception = callback_failed
        sys.unraisablehook = unraisable_failed
        app.withdraw()
        with (
            patch.object(module.messagebox, "showerror", side_effect=unexpected_dialog),
            patch.object(module.messagebox, "askyesno", side_effect=unexpected_dialog),
            patch.object(module, "lookup_word_free", side_effect=unexpected_lexical_lookup),
        ):
            begin = time.perf_counter()
            app._load_project(root)
            pump(lambda: app.current_page == pages[0] and app.image is not None,
                 "installed wheel project load")
            open_seconds = time.perf_counter() - begin
            for i in list(range(1, 40)) + list(range(38, -1, -1)):
                begin = time.perf_counter()
                assert app._request_page_load(i)
                pump(lambda: app.current_page == pages[i] and app._pending_page_index is None,
                     f"page {i}")
                timings.append(time.perf_counter() - begin)
                assert app.current_index == i
                assert app.image.getpixel((0, 0)) == colors[i]
                assert [entry.word for entry in app.entries] == [f"word-{i:03d}"]
            app.entries[0].word = "edited-installed-wheel"
            app.save_pdic(silent=True, sync_editors=False)
            app.redraw()
            assert [entry.word for entry in read_pdic(pdic_path(pages[0]))] == ["edited-installed-wheel"]
            assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in pages] == hashes
            assert not callback_errors
            print("[installed-wheel] real Tk navigation and PDIC persistence: PASS", flush=True)
            if not gui_only:
                high_resolution = _exercise_high_resolution(app, pump, Path.cwd() / "large-project")
                large_project = _exercise_large_project(app, pump, Path.cwd() / "stress-project")
                thousand_page_index = _exercise_thousand_page_index(app, pump, Path.cwd() / "index-project")
                batch_native_ocr = _exercise_batch_native_ocr(app, pump, Path.cwd() / "batch-ocr-project", module)
                parallel_ocr = _exercise_batch_native_ocr(
                    app, pump, Path.cwd() / "parallel-ocr-project", module, parallel=True,
                )
                assert parallel_ocr["source_hashes"] == batch_native_ocr["source_hashes"]
                assert parallel_ocr["sidecar_hashes"] == batch_native_ocr["sidecar_hashes"]
                batch_native_ocr["comparison_summary"] = _native_ocr_comparison(
                    batch_native_ocr, parallel_ocr,
                )
                batch_native_ocr["parallel_comparison"] = parallel_ocr
                print("[installed-wheel] serial/two-worker native OCR exact PDIC/OCRed byte parity: PASS", flush=True)
                app._load_project(root)
                pump(lambda: app.current_page == pages[0] and app.image is not None,
                     "return from high-resolution project")
                assert [entry.word for entry in app.entries] == ["edited-installed-wheel"]
            if high_resolution_cycles:
                gray_navigation = _exercise_gray_navigation_reuse(
                    app, pump, Path.cwd() / "gray-navigation-project",
                )
                print("[gray-navigation-reuse] " + json.dumps(gray_navigation, sort_keys=True), flush=True)
                app._load_project(root)
                pump(lambda: app.current_page == pages[0] and app.image is not None,
                     "return from indexed gray navigation project")
                high_resolution_diagnostic = _exercise_high_resolution_diagnostic(
                    app, pump, root, pages, hashes, high_resolution_cycles,
                )
                print("[high-resolution-diagnostic] " + json.dumps(high_resolution_diagnostic, sort_keys=True), flush=True)
            if mixed_diagnostic_cycles:
                mixed_diagnostic = _exercise_production_endurance(
                    app, pump, module, root, pages, hashes, 0,
                    diagnostic_cycles=mixed_diagnostic_cycles,
                )
                print("[mixed-memory-diagnostic] " + json.dumps(mixed_diagnostic, sort_keys=True), flush=True)
            if endurance_minutes:
                endurance = _exercise_production_endurance(
                    app, pump, module, root, pages, hashes, endurance_minutes,
                )
                print("[production-endurance] " + json.dumps(endurance, sort_keys=True), flush=True)
            _exercise_native_ruler_reuse(app)
            batch_directory = Path.cwd() / "batch-fixtures"
            _exercise_batch_controls(app, pump, batch_directory)
            assert app.load_page(0, skip_current_save=True) is not False
            _exercise_batch_close(app, pump, batch_directory, pages[0], module)
            assert not callback_errors
            assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in pages] == hashes
    finally:
        try:
            if app.winfo_exists():
                app.destroy()
        except TclError:
            pass
        finally:
            sys.unraisablehook = previous_unraisable

    assert not callback_errors, callback_errors
    p95 = sorted(timings)[int(0.95 * (len(timings) - 1))]
    current_rss_bytes, peak_rss_bytes = _process_memory_bytes()
    print(json.dumps({
        "platform": sys.platform,
        "installed_version": __version__,
        "pages": len(pages), "async_navigation_count": len(timings),
        "project_open_seconds": round(open_seconds, 4),
        "navigation_p50_seconds": round(statistics.median(timings), 4),
        "navigation_p95_seconds": round(p95, 4),
        "navigation_max_seconds": round(max(timings), 4),
        "native_ocr_p50_seconds": round(statistics.median(ocr_times), 4) if ocr_times else None,
        "pc_bench_seeded_text": pc_bench_seeded_text,
        "peak_rss_bytes": peak_rss_bytes,
        "final_rss_bytes": current_rss_bytes,
        "source_images_unchanged": True,
        "real_batch_pause_resume_stop": True,
        "real_parallel_failure_drain": True,
        "real_batch_close_failure_and_success": True,
        "high_resolution": high_resolution,
        "large_project": large_project,
        "thousand_page_index": thousand_page_index,
        "batch_native_ocr": batch_native_ocr,
        "production_endurance": endurance,
        "high_resolution_diagnostic": high_resolution_diagnostic,
        "mixed_memory_diagnostic": mixed_diagnostic,
    }, sort_keys=True), flush=True)


def main() -> int:
    import argparse
    import math
    parser = argparse.ArgumentParser(description="Installed-wheel smoke and opt-in production endurance")
    parser.add_argument("--installed", type=Path)
    parser.add_argument("--gui-only", action="store_true")
    parser.add_argument("--endurance-minutes", type=float, default=0)
    parser.add_argument("--high-resolution-cycles", type=int, default=0,
                        help="short high-resolution memory attribution run (not endurance acceptance)")
    parser.add_argument("--mixed-diagnostic-cycles", type=int, default=0,
                        help="repeat the full production workload for diagnosis, not endurance acceptance")
    args = parser.parse_args()
    if not math.isfinite(args.endurance_minutes) or not 0 <= args.endurance_minutes <= 240:
        parser.error("endurance minutes must be between 0 and 240")
    if args.gui_only and args.endurance_minutes:
        parser.error("endurance requires native OCR; cannot combine with --gui-only")
    if not 0 <= args.high_resolution_cycles <= 32:
        parser.error("high-resolution cycles must be between 0 and 32")
    if args.high_resolution_cycles and (args.gui_only or args.endurance_minutes):
        parser.error("high-resolution diagnostic requires native OCR and a separate run from endurance")
    if not 0 <= args.mixed_diagnostic_cycles <= 16:
        parser.error("mixed diagnostic cycles must be between 0 and 16")
    if args.mixed_diagnostic_cycles and (args.gui_only or args.endurance_minutes or args.high_resolution_cycles):
        parser.error("mixed diagnostic requires a separate native OCR run")
    if args.installed is not None:
        _run_installed(args.installed, gui_only=args.gui_only, endurance_minutes=args.endurance_minutes,
                       high_resolution_cycles=args.high_resolution_cycles,
                       mixed_diagnostic_cycles=args.mixed_diagnostic_cycles)
        return 0
    gui_only = args.gui_only
    repo = Path(__file__).resolve().parents[1]
    wheels = sorted((repo / "dist").glob("picture_capture_restored-*.whl"))
    if len(wheels) != 1:
        raise RuntimeError(f"expected exactly one built wheel; found {len(wheels)}")
    with tempfile.TemporaryDirectory(prefix="pc-wheel-smoke-") as temp:
        directory = Path(temp)
        target = directory / "installed"
        home = directory / "home"
        home.mkdir()
        subprocess.run(["uv", "pip", "install", "--no-deps", "--no-index",
                        "--target", str(target), str(wheels[0])], check=True, timeout=90)
        env = os.environ.copy()
        env.update(PYTHONPATH=str(target), HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                   XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"))
        if sys.platform == "win32":
            for name in ("APPDATA", "LOCALAPPDATA"):
                folder = home / name
                folder.mkdir()
                env[name] = str(folder)
            env["USERPROFILE"] = str(home)
        command = [sys.executable, "-P", str(Path(__file__).resolve()), "--installed", str(target)]
        if gui_only:
            command.append("--gui-only")
        if args.endurance_minutes:
            command.extend(("--endurance-minutes", str(args.endurance_minutes)))
        if args.high_resolution_cycles:
            command.extend(("--high-resolution-cycles", str(args.high_resolution_cycles)))
        if args.mixed_diagnostic_cycles:
            command.extend(("--mixed-diagnostic-cycles", str(args.mixed_diagnostic_cycles)))
        subprocess.run(command, cwd=directory, env=env, check=True,
                       timeout=780 + args.endurance_minutes * 60 + (600 if args.endurance_minutes else 0)
                       + args.high_resolution_cycles * 60 + args.mixed_diagnostic_cycles * 180)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
