"""Private saved-scan predecode transfers only the exact observed bytes."""
from pathlib import Path
from threading import Event
from time import monotonic, sleep
import hashlib
import os
import subprocess
import sys

import pytest
from PIL import Image, ImageOps

from picture_capture.preprocess.page_pixels import normalize_page_rgb
from picture_capture.runtime.source_file_stamp import source_file_stamp
from picture_capture.ui import startup_scan_prefetch as owner


def witness(page):
    with page.open("rb") as source:
        return ((str(page), *source_file_stamp(source)),)


def make_scan(page, mode="RGB", value=60):
    with Image.new(mode, (320, 400), (value, value, value) if mode == "RGB" else value) as image:
        image.save(page, dpi=(254, 254))


@pytest.mark.parametrize("mode", ["RGB", "L", "P"])
def test_private_prefetched_native_pixels_seed_and_dpi_match(mode, tmp_path):
    page = tmp_path / "001.png"
    make_scan(page, mode)
    source = page.read_bytes()
    prefetch = owner.StartupScanPrefetch(page)
    try:
        assert prefetch._finished.wait(8)
        result = prefetch.take(page, witness(page))
        assert result is not None
        capture, image, dpi, grayscale = result
        try:
            with Image.open(page) as opened, normalize_page_rgb(opened) as expected:
                assert image.mode == expected.mode == "RGB"
                assert image.size == expected.size and image.tobytes() == expected.tobytes()
                assert image.info == expected.info
            assert dpi == pytest.approx((254, 254), rel=.001)
            assert capture.digest == hashlib.sha256(source).digest()
            known_gray, _ = capture.display_gray_proof(
                image, (160, 200), Image.Resampling.LANCZOS, "light", grayscale,
            )
            seed = capture.snapshot(image, known_gray)
            assert seed is not None
            taken = seed.take(page, capture.digest)
            assert taken is not None
            pixels, _ = taken
            try:
                assert pixels.tobytes() == image.tobytes()
            finally:
                pixels.close()
            assert prefetch.take(page, witness(page)) is None
            assert page.read_bytes() == source
        finally:
            capture.close()
            image.close()
    finally:
        prefetch.close()


@pytest.mark.parametrize("change", ["stamp", "digest", "wrong-page", "bad-witness"])
def test_drift_discards_the_private_image_even_if_observed_stamp_matches(tmp_path, monkeypatch, change):
    page = tmp_path / "001.png"
    make_scan(page)
    expected = witness(page)
    prefetch = owner.StartupScanPrefetch(page)
    assert prefetch._finished.wait(8)
    stale = prefetch._value[2]
    if change == "wrong-page":
        other = tmp_path / "002.png"
        make_scan(other, value=99)
        assert prefetch.take(other, witness(other)) is None
    elif change == "bad-witness":
        assert prefetch.take(page, ()) is None
    else:
        make_scan(page, value=99)
        if change == "digest":
            # Even a filesystem/provider returning the old change witness
            # cannot authorize adoption of the wrong compressed bytes.
            monkeypatch.setattr(owner, "source_file_stamp", lambda _: expected[0][1:])
            actual = expected
        else:
            actual = witness(page)
            assert actual != expected
        assert prefetch.take(page, actual) is None
    with pytest.raises(ValueError, match="closed"):
        stale.getpixel((0, 0))


@pytest.mark.parametrize("cancel", ["close", "timeout"])
def test_canceled_or_slow_prefetch_never_blocks_or_leaks_result(tmp_path, monkeypatch, cancel):
    page = tmp_path / "001.png"
    make_scan(page)
    started, resume, released = Event(), Event(), Event()
    image = Image.new("RGB", (2, 2))
    class Capture:
        def close(self):
            released.set()
    def slow(self):
        started.set()
        assert resume.wait(5)
        return witness(page)[0], Capture(), image, None, False
    monkeypatch.setattr(owner.StartupScanPrefetch, "_decode", slow)
    monkeypatch.setattr(owner, "_WAIT_SECONDS", .01)
    obj = owner.StartupScanPrefetch(page)
    assert started.wait(5)
    try:
        start = monotonic()
        if cancel == "close":
            obj.close()
        else:
            assert obj.take(page, witness(page)) is None
        assert monotonic() - start < .5
    finally:
        resume.set()
        assert released.wait(5)
    deadline = monotonic() + 5
    while monotonic() < deadline:
        try:
            image.getpixel((0, 0))
        except ValueError:
            break
        sleep(.01)
    else:
        pytest.fail("Canceled private image retained")
    obj.close()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX special-file fixture")
def test_speculation_refuses_special_file_without_blocking(tmp_path):
    page = tmp_path / "001.png"
    os.mkfifo(page)
    obj = owner.StartupScanPrefetch(page)
    try:
        assert obj._finished.wait(2)
        assert obj._value is None
    finally:
        obj.close()


@pytest.mark.parametrize("kind", ["rotated-jpeg", "alpha-png", "indexed-alpha-png", "rotated-indexed-alpha-png"])
def test_prefetched_orientation_and_white_composite_are_canonical(kind, tmp_path):
    page = tmp_path / ("001.jpg" if kind == "rotated-jpeg" else "001.png")
    if kind == "rotated-jpeg":
        with Image.new("RGB", (53, 81), (25, 60, 110)) as scan:
            exif = scan.getexif()
            exif[274] = 6
            scan.save(page, exif=exif, dpi=(300, 300))
    elif kind == "alpha-png":
        with Image.new("RGBA", (53, 81), (25, 60, 110, 100)) as scan:
            scan.save(page)
    else:
        with Image.new("P", (53, 81)) as scan:
            scan.putpalette([10, 20, 30, 40, 60, 80, 120, 140, 160])
            scan.putdata([i % 3 for i in range(53 * 81)])
            exif = scan.getexif()
            if kind == "rotated-indexed-alpha-png":
                exif[274] = 6
            scan.save(page, transparency=bytes([0, 128]), exif=exif)
    raw = page.read_bytes()
    receipt = owner.StartupScanPrefetch(page)
    try:
        assert receipt._finished.wait(5)
        taken = receipt.take(page, witness(page))
        assert taken is not None
        capture, image, _, _ = taken
        try:
            with (Image.open(page) as opened, ImageOps.exif_transpose(opened) as oriented,
                  oriented.convert("RGBA") as rgba, Image.new("RGB", rgba.size, "white") as expected):
                expected.paste(rgba, (0, 0), rgba)
                assert image.mode == expected.mode == "RGB"
                assert image.size == expected.size
                assert image.tobytes() == expected.tobytes()
            assert page.read_bytes() == raw
        finally:
            capture.close()
            image.close()
    finally:
        receipt.close()


@pytest.mark.parametrize("budget", ["pixels", "compressed"])
def test_over_budget_speculation_never_normalizes_or_reads_large_source(tmp_path, monkeypatch, budget):
    page = tmp_path / "large.png"
    calls = []
    def over_budget(*args, **kwargs):
        calls.append(True)
        raise RuntimeError("over-budget speculative operation")
    if budget == "pixels":
        # Native gray seed supports a larger idle plane, but speculative
        # full RGB decode has its own conservative memory bound.
        with Image.new("L", (4001, 4000), 128) as scan:
            scan.save(page)
        assert page.stat().st_size < owner._MAX_COMPRESSED
        monkeypatch.setattr(owner, "normalize_owned_decoder_rgb", over_budget)
    else:
        with page.open("wb") as file:
            file.truncate(owner._MAX_COMPRESSED + 1)
        monkeypatch.setattr(owner, "decode_observed_source", over_budget)
    receipt = owner.StartupScanPrefetch(page)
    try:
        assert receipt._finished.wait(5)
        assert receipt.take(page, witness(page)) is None
        assert not calls
    finally:
        receipt.close()


def test_alternate_project_opener_does_not_adopt_speculation(tmp_path):
    from types import SimpleNamespace
    app = SimpleNamespace()
    page = tmp_path / "001.png"
    make_scan(page)
    receipt = owner.StartupScanPrefetch(page)
    assert receipt._finished.wait(5)
    assert receipt._value is not None
    old_image = receipt._value[2]
    vars(app)[owner._OWNER] = receipt
    class Alternate:
        pass
    try:
        assert owner.detach_startup_scan_prefetch(
            app, tmp_path, eligible=True, project_type=Alternate,
            open_image=Image.open, normalize=normalize_page_rgb,
        ) is None
        with pytest.raises(ValueError, match="closed"):
            old_image.getpixel((0, 0))
    finally:
        owner.clear_startup_scan_prefetch(app)


def test_bad_saved_image_is_only_an_optional_prefetch_miss(tmp_path):
    page = tmp_path / "bad.png"
    page.write_bytes(b"not an image")
    receipt = owner.StartupScanPrefetch(page)
    try:
        assert receipt._finished.wait(5)
        assert receipt.take(page, witness(page)) is None
    finally:
        receipt.close()


@pytest.mark.parametrize("scenario", ["saved", "source-changed", "manual-other", "startup-failure", "alternate-opener", "load-launch-failure"])
def test_native_saved_session_scan_prefetch_and_authoritative_fallback(tmp_path, scenario):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA",
                                         "LOCALAPPDATA", "XDG_CONFIG_HOME",
                                         "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    run = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                         str(tmp_path), scenario], env=env,
                         capture_output=True, text=True, timeout=90)
    if run.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(run.stderr.strip())
    assert run.returncode == 0, run.stdout + run.stderr


def _exercise(home, scenario):
    import json
    import tkinter as tk
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry, ProjectState
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path
    from picture_capture.ui import project_session_workflow, startup_scan_prefetch

    def project(name, gray):
        root = home / name
        root.mkdir()
        ensure_project_storage(root, __version__)
        page = root / "001.png"
        make_scan(page, value=gray)
        AppSettings(columns=1, column_width=220, start_y=40,
                    review_network_lookup_enabled=False).to_json(settings_path(root))
        assert write_pdic(pdic_path(page), [Entry("啁𠯩", 80, 110)], 320, ("001", "@", "@"))
        return root, page
    root, page = project("dictionary", 60)
    other, other_page = project("another", 99)
    module = build_application()
    session_path = module.PictureCaptureApp._default_session_state_path()
    session_path.parent.mkdir(parents=True, exist_ok=True)
    session_path.write_text(json.dumps({
        "last_project": str(root), "last_page": page.name, "last_page_index": 0,
        "image_suffix": ".png", "workspace_mode": "最大", "appearance_mode": "light",
    }), encoding="utf-8")

    events = []
    held = []
    original_build = module.PictureCaptureApp._build_ui
    original_take = startup_scan_prefetch.StartupScanPrefetch.take
    original_decode = project_session_workflow.decode_observed_page
    def build(app):
        receipt = vars(app).get(startup_scan_prefetch._OWNER)
        if scenario == "alternate-opener":
            assert receipt is None
            events.append("build")
            return original_build(app)
        assert receipt is not None, "private startup read not launched before UI build"
        held.append(receipt)
        if scenario in {"source-changed", "startup-failure", "manual-other", "load-launch-failure"}:
            assert receipt._finished.wait(8)
            assert receipt._value is not None
            if scenario == "source-changed":
                make_scan(page, value=72)
            elif scenario == "startup-failure":
                raise RuntimeError("synthetic UI build failure")
        events.append("build")
        return original_build(app)
    def take(self, *args):
        result = original_take(self, *args)
        events.append(("take", result is not None))
        return result
    def decode(*args, **kwargs):
        events.append("ordinary-decode")
        return original_decode(*args, **kwargs)
    module.PictureCaptureApp._build_ui = build
    startup_scan_prefetch.StartupScanPrefetch.take = take
    project_session_workflow.decode_observed_page = decode
    original_start = module.PictureCaptureApp._start_ui_worker
    if scenario == "load-launch-failure":
        def reject_project(self, key, *args, **kwargs):
            if key == "project-load":
                raise RuntimeError("synthetic project worker launch failure")
            return original_start(self, key, *args, **kwargs)
        module.PictureCaptureApp._start_ui_worker = reject_project
    original_open = ProjectState.__dict__["open"]
    if scenario == "alternate-opener":
        ProjectState.open = classmethod(lambda cls, path: None)
    try:
        app = module.PictureCaptureApp()
    except tk.TclError as error:
        if sys.platform.startswith("linux") and "display" in str(error).lower():
            print(error, file=sys.stderr)
            return 77
        raise
    except RuntimeError as error:
        if scenario == "startup-failure" and str(error) == "synthetic UI build failure":
            assert held[0]._closed and held[0]._value is None
            return 0
        raise
    finally:
        if scenario == "alternate-opener":
            ProjectState.open = original_open
    try:
        if scenario == "load-launch-failure":
            deadline = monotonic() + 10
            while monotonic() < deadline:
                app.update()
                if "后台项目加载未能启动" in app.status_var.get():
                    break
                sleep(.01)
            else:
                raise AssertionError(app.status_var.get())
            assert held[0]._closed and held[0]._value is None
            assert app.project is None
            assert startup_scan_prefetch._OWNER not in vars(app)
            return 0
        if scenario == "manual-other":
            app._load_project(other)
        target = other_page if scenario == "manual-other" else page
        deadline = monotonic() + 20
        while monotonic() < deadline:
            app.update()
            if app.current_page == target and app.image is not None and not app._ui_worker_key_active("project-load"):
                break
            sleep(.015)
        else:
            raise AssertionError(app.status_var.get())
        assert app.image.getpixel((0, 0)) == ({"saved": (60,)*3, "source-changed": (72,)*3, "manual-other": (99,)*3, "alternate-opener": (60,)*3}[scenario])
        assert events[0] == "build"
        if scenario == "saved":
            assert ("take", True) in events and "ordinary-decode" not in events
        elif scenario == "source-changed":
            assert ("take", False) in events and "ordinary-decode" in events
        else:
            assert not any(isinstance(event, tuple) for event in events)
            assert "ordinary-decode" in events
        if scenario == "alternate-opener":
            assert not held
        else:
            assert held[0]._closed and held[0]._value is None
        assert startup_scan_prefetch._OWNER not in vars(app)
        source = target.read_bytes()
        app.save_pdic()
        assert read_pdic(pdic_path(target))[0].word == "啁𠯩"
        assert target.read_bytes() == source
        if scenario == "saved":
            app.open_review()
            deadline = monotonic() + 15
            while monotonic() < deadline:
                app.update()
                review = app.review_window
                if review is not None and len(review.vars) == 1:
                    break
                sleep(.01)
            assert review.vars[0].get() == "啁𠯩"
            review._close_review()
    finally:
        if scenario == "load-launch-failure":
            module.PictureCaptureApp._start_ui_worker = original_start
        app.on_close()
    return 0


if __name__ == "__main__":
    sys.exit(_exercise(Path(sys.argv[1]), sys.argv[2]))
