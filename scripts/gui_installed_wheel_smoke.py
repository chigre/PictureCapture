"""Install the built wheel outside the checkout; run real Tk/OCR on synthetic data.

Linux release smoke: no real dictionary scans, external OCR services, model
downloads, or guessed performance threshold. Record latency and peak RSS;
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


def _run_installed(target: Path) -> None:
    import hashlib
    import resource
    from unittest.mock import patch

    import picture_capture
    from PIL import Image, ImageDraw, ImageFont
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.models import AppSettings, Entry
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.ocr_channel import OcrChannelSession
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    assert Path(picture_capture.__file__).resolve().is_relative_to(target.resolve()), (
        "smoke imported the checkout rather than the installed wheel"
    )
    root = Path.cwd() / "synthetic-project"
    root.mkdir()
    ensure_project_storage(root, __version__)
    settings = AppSettings()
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

    # Real native Tesseract through the shipped channel, including TSV boxes.
    font = ImageFont.truetype("DejaVuSans.ttf", 70)
    expected = "Picture Capture 123"
    with Image.new("RGB", (1100, 220), "white") as crop:
        ImageDraw.Draw(crop).text((50, 35), expected, font=font, fill="black")
        session = OcrChannelSession(AppSettings(tesseract_language="eng", ocr_executable="tesseract"))
        ocr_times = []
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

    module = build_application()
    app = module.PictureCaptureApp()
    callback_errors = []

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

    timings = []
    try:
        app.report_callback_exception = callback_failed
        app.withdraw()
        with patch.object(module.messagebox, "showerror", side_effect=unexpected_dialog), patch.object(
            module.messagebox, "askyesno", side_effect=unexpected_dialog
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
            assert [entry.word for entry in read_pdic(pdic_path(pages[0]))] == ["edited-installed-wheel"]
            assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in pages] == hashes
            assert not callback_errors
            print("[installed-wheel] real Tk navigation and PDIC persistence: PASS", flush=True)
            _exercise_batch_controls(app, pump, Path.cwd() / "batch-fixtures")
            assert not callback_errors
            assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in pages] == hashes
    finally:
        app.destroy()

    p95 = sorted(timings)[int(0.95 * (len(timings) - 1))]
    print(json.dumps({
        "installed_version": __version__,
        "pages": len(pages), "async_navigation_count": len(timings),
        "project_open_seconds": round(open_seconds, 4),
        "navigation_p50_seconds": round(statistics.median(timings), 4),
        "navigation_p95_seconds": round(p95, 4),
        "navigation_max_seconds": round(max(timings), 4),
        "native_ocr_p50_seconds": round(statistics.median(ocr_times), 4),
        "peak_rss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "source_images_unchanged": True,
        "real_batch_pause_resume_stop": True,
        "real_parallel_failure_drain": True,
    }, sort_keys=True), flush=True)


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--installed":
        _run_installed(Path(sys.argv[2]))
        return 0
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
        subprocess.run([sys.executable, "-P", str(Path(__file__).resolve()), "--installed", str(target)],
                       cwd=directory, env=env, check=True, timeout=240)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
