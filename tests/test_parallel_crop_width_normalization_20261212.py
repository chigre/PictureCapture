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
