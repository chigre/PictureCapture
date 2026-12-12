"""Bounded PNG postprocessing preserves pixels, ownership and cancellation."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event, Lock, get_ident
import shutil

import pytest
from PIL import Image

from picture_capture.crop import export_output as output


def fixture(root, count=12):
    for index in range(count):
        path = root / "QT" / ("PWW" if index % 2 else "PIC")
        path.mkdir(parents=True, exist_ok=True)
        name = f"{index:03d}_WW_001.png" if index % 2 else f"{index:03d}_PIC_001.png"
        image = Image.new("RGBA", (20 + index, 24), "white")
        try:
            image.putpixel((0, 0), (index, 10, 20, 255))
            image.save(path / name)
        finally:
            image.close()


def config():
    return {"entry_width_mode": "fixed", "entry_fixed_width": 40,
            "entry_transparent_background": True, "illustration_transparent_background": True}


def test_parallel_and_serial_are_byte_identical(tmp_path):
    serial = tmp_path / "serial"
    parallel = tmp_path / "parallel"
    fixture(serial)
    shutil.copytree(serial, parallel)
    expected = output.normalize_project_crop_widths(serial, config())
    reports = []
    actual = output.normalize_project_crop_widths(parallel, config(), max_workers=2,
                                                   progress=lambda *args: reports.append(args))
    assert actual == expected
    assert reports == [(i, 12) for i in range(1, 13)]
    for path in serial.rglob("*.png"):
        assert path.read_bytes() == (parallel / path.relative_to(serial)).read_bytes()


def test_worker_overlap_and_single_coordinator_callbacks(tmp_path, monkeypatch):
    fixture(tmp_path, 2)
    barrier = Barrier(2, timeout=5)
    threads = set()
    callback_threads = []
    original = output._pad_png
    def wrapped(*args, **kwargs):
        threads.add(get_ident())
        barrier.wait()
        return original(*args, **kwargs)
    monkeypatch.setattr(output, "_pad_png", wrapped)
    output.normalize_project_crop_widths(tmp_path, config(), max_workers=8,
                                         progress=lambda *args: callback_threads.append(get_ident()))
    assert len(threads) == 2 and get_ident() not in threads
    assert callback_threads == [get_ident(), get_ident()]


def test_cancel_drains_started_jobs_without_dispatching_more(tmp_path, monkeypatch):
    fixture(tmp_path)
    stop = Event()
    barrier = Barrier(2, timeout=5)
    lock = Lock()
    started = []
    finished = []
    original = output._pad_png
    def wrapped(path, *args, **kwargs):
        with lock:
            started.append(path)
        barrier.wait()
        stop.set()
        result = original(path, *args, **kwargs)
        with lock:
            finished.append(path)
        return result
    monkeypatch.setattr(output, "_pad_png", wrapped)
    with pytest.raises(InterruptedError):
        output.normalize_project_crop_widths(tmp_path, config(), max_workers=2, cancelled=stop.is_set)
    assert len(started) == 2
    assert set(started) == set(finished)
    assert not list(tmp_path.rglob("*.tmp.png"))


def test_overlapping_globs_are_dispatched_once(tmp_path):
    root = tmp_path / "QT"
    (root / "PIC").mkdir(parents=True)
    path = root / "PIC" / "a_PIC_x_WW_001.png"
    Image.new("RGB", (10, 4), "white").save(path)
    reports = []
    output.normalize_project_crop_widths(tmp_path, config(), max_workers=2,
                                         progress=lambda *args: reports.append(args))
    assert reports == [(1, 1)]


def test_worker_failure_drains_other_started_write_before_return(tmp_path, monkeypatch):
    fixture(tmp_path)
    barrier = Barrier(2, timeout=5)
    failed = Event()
    release = Event()
    lock = Lock()
    started = []
    completed = []
    original = output._pad_png

    def wrapped(path, *args, **kwargs):
        with lock:
            started.append(path)
            first = len(started) == 1
        barrier.wait()
        if first:
            failed.set()
            raise OSError("fixture encode failure")
        assert release.wait(5)
        result = original(path, *args, **kwargs)
        completed.append(path)
        return result

    monkeypatch.setattr(output, "_pad_png", wrapped)
    with ThreadPoolExecutor(max_workers=1) as owner:
        future = owner.submit(output.normalize_project_crop_widths, tmp_path, config(), max_workers=2)
        try:
            assert failed.wait(5)
            assert not future.done()
        finally:
            release.set()
        with pytest.raises(OSError, match="fixture encode failure"):
            future.result(timeout=5)
    assert len(started) == 2
    assert len(completed) == 1
    assert not list(tmp_path.rglob("*.tmp.png"))


def _auto_fixture(root):
    import json

    folder = root / "QT" / "PWW"
    folder.mkdir(parents=True)
    for i, width in enumerate((24, 28, 32, 36)):
        name = f"{i:03d}_WW_001.png"
        with Image.new("RGBA", (40, 50), (10, 20, 30, 0)) as image:
            image.paste((255, 255, 255, 255), (0, 0, width, 50))
            image.putpixel((0, 0), (10, 20, 30, 255))
            image.save(folder / name)
        (folder / f"{i:03d}.PWWWidths.json").write_text(
            json.dumps({name: width}), encoding="utf-8")
    return {"entry_width_mode": "auto", "entry_transparent_background": True}


def test_auto_probe_parallel_parity_and_two_phase_publication(tmp_path, monkeypatch):
    serial, parallel = tmp_path / "serial", tmp_path / "parallel"
    settings = _auto_fixture(serial)
    shutil.copytree(serial, parallel)
    expected = output.normalize_project_crop_widths(serial, settings)
    barrier = Barrier(2, timeout=5)
    lock = Lock()
    threads = set()
    probes = []
    original_probe, original_pad = output._verified_natural_width, output._pad_png
    publishing = Event()

    def probe(*args, **kwargs):
        if not publishing.is_set():
            with lock:
                threads.add(get_ident())
            barrier.wait()
            result = original_probe(*args, **kwargs)
            with lock:
                probes.append(result)
            return result
        return original_probe(*args, **kwargs)

    def pad(*args, **kwargs):
        assert len(probes) == 4
        publishing.set()
        return original_pad(*args, **kwargs)

    monkeypatch.setattr(output, "_verified_natural_width", probe)
    monkeypatch.setattr(output, "_pad_png", pad)
    reports = []
    actual = output.normalize_project_crop_widths(parallel, settings, max_workers=8,
        progress=lambda *args: reports.append((get_ident(), args)))
    assert actual == expected and actual["target_width"] == 36
    assert len(threads) == 2 and get_ident() not in threads
    assert reports == [(get_ident(), (i, 4)) for i in range(1, 5)]
    for path in serial.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (parallel / path.relative_to(serial)).read_bytes()


def test_auto_probe_failure_prevents_all_publication(tmp_path, monkeypatch):
    settings = _auto_fixture(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    def fail(*args, **kwargs):
        raise OSError("fixture read failure")

    def forbidden(*args, **kwargs):
        pytest.fail("publication started before all probes succeeded")

    monkeypatch.setattr(output, "_verified_natural_width", fail)
    monkeypatch.setattr(output, "_pad_png", forbidden)
    with pytest.raises(OSError, match="fixture read failure"):
        output.normalize_project_crop_widths(tmp_path, settings, max_workers=2)
    assert all(p.read_bytes() == data for p, data in before.items())


def test_auto_probe_cancel_drains_reads_without_writes(tmp_path, monkeypatch):
    settings = _auto_fixture(tmp_path)
    stop = Event()
    barrier = Barrier(2, timeout=5)
    lock = Lock()
    started, completed = [], []
    original = output._verified_natural_width

    def probe(*args, **kwargs):
        with lock:
            started.append(get_ident())
        barrier.wait()
        stop.set()
        result = original(*args, **kwargs)
        with lock:
            completed.append(get_ident())
        return result

    def forbidden(*args, **kwargs):
        pytest.fail("publication must not start after probe cancellation")

    monkeypatch.setattr(output, "_verified_natural_width", probe)
    monkeypatch.setattr(output, "_pad_png", forbidden)
    with pytest.raises(InterruptedError):
        output.normalize_project_crop_widths(tmp_path, settings, max_workers=2, cancelled=stop.is_set)
    assert len(started) == len(completed) == 2
    assert set(started) == set(completed)


@pytest.mark.parametrize("workers", [1, 2])
def test_auto_width_skips_proof_below_established_upper_bound(tmp_path, monkeypatch, workers):
    import json

    folder = tmp_path / "QT" / "PWW"
    folder.mkdir(parents=True)
    # First pair establishes a maximum of 100. The rest are physically
    # narrower, including a stale manifest that must not affect the maximum.
    for i, (physical, declared) in enumerate([(100, 100), (100, 100),
                                               (80, 5), (70, 10), (60, 1000)]):
        name = f"{i:03d}_WW_001.png"
        with Image.new("RGB", (physical, 10), "white") as image:
            image.putpixel((0, 0), (0, 0, 0))
            image.save(folder / name)
        (folder / f"{i:03d}.PWWWidths.json").write_text(
            json.dumps({name: declared}), encoding="utf-8")
    proofs = []
    original = output._verified_natural_width

    def observe(image, declared):
        proofs.append((image.width, declared))
        return original(image, declared)

    monkeypatch.setattr(output, "_verified_natural_width", observe)
    stats = output.normalize_project_crop_widths(
        tmp_path, {"entry_width_mode": "auto"}, max_workers=workers)
    assert stats == {"target_width": 100, "entries_padded": 3,
                     "illustrations_padded": 0, "oversize": 0}
    assert proofs and all(physical == 100 for physical, declared in proofs)
    for path in folder.glob("*.png"):
        with Image.open(path) as image:
            assert image.size == (100, 10)
            assert image.getpixel((0, 0)) == (0, 0, 0)


def test_auto_width_skip_never_replaces_publication_padding_proof(tmp_path, monkeypatch):
    import json

    folder = tmp_path / "QT" / "PWW"
    folder.mkdir(parents=True)
    with Image.new("RGBA", (100, 10), (0, 0, 0, 255)) as image:
        image.save(folder / "a_WW_001.png")
    path = folder / "b_WW_001.png"
    with Image.new("RGBA", (80, 10), (10, 20, 30, 0)) as image:
        image.putpixel((0, 0), (0, 0, 0, 255))
        image.save(path)
    (folder / "b.PWWWidths.json").write_text(
        json.dumps({path.name: 5}), encoding="utf-8")
    calls = []
    original = output._verified_natural_width
    def observe(image, declared):
        calls.append((image.width, declared))
        return original(image, declared)
    monkeypatch.setattr(output, "_verified_natural_width", observe)
    stats = output.normalize_project_crop_widths(tmp_path, {
        "entry_width_mode": "auto", "entry_transparent_background": True,
    })
    assert stats["target_width"] == 100
    assert calls.count((80, 5)) == 1  # publication only
    with Image.open(path) as result:
        assert result.getpixel((79, 0)) == (0, 0, 0, 0)
        assert result.getpixel((0, 0)) == (0, 0, 0, 255)
