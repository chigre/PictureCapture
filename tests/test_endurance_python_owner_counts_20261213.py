"""Endurance owner counts are bounded, content-free observations."""
import gc
import json
from pathlib import Path
import runpy
import weakref

import pytest


@pytest.fixture(scope="module")
def count_owners():
    script = Path(__file__).resolve().parents[1] / "scripts" / "gui_installed_wheel_smoke.py"
    return runpy.run_path(str(script))["_endurance_python_owner_counts"]


def test_python_owner_counts_do_not_retain_objects_or_force_collection(count_owners, monkeypatch):
    names = [
        ("picture_capture.models", "ProjectState"), ("picture_capture.app", "ReviewWindow"),
        ("picture_capture.app", "ReviewWindow"), ("picture_capture.app", "PictureCaptureApp"),
        ("picture_capture.models", "Entry"), ("picture_capture.foo", "Other"),
        ("tkinter", "StringVar"), ("tkinter.ttk", "Treeview"), ("tkinter.font", "Font"),
        ("PIL.ImageTk", "PhotoImage"), ("concurrent.futures._base", "Future"),
        ("threading", "Thread"), ("queue", "Queue"), ("other", "ReviewWindow"),
    ]
    snapshot = [type(name, (), {"__module__": module})() for module, name in names]
    refs = [weakref.ref(obj) for obj in snapshot]

    def prohibited(*args, **kwargs):
        raise AssertionError("forced collection")

    monkeypatch.setattr(gc, "collect", prohibited)
    result = count_owners(snapshot)
    assert result == {
        "python_gc_tracked_objects": 14,
        "python_owner_counts": dict(project_states=1, review_windows=2,
            entry_models=1, app_instances=1, tk_objects=3, tkinter_fonts=1,
            tkinter_variables=1, image_tk_objects=1, futures=1,
            thread_objects=1, queue_objects=1, picture_capture_objects=6),
    }
    json.dumps(result)
    snapshot.clear()
    assert all(ref() is None for ref in refs)


def test_owner_counts_empty_and_unusual_module(count_owners):
    unusual = type("Weird", (), {"__module__": None})()
    assert count_owners([])["python_gc_tracked_objects"] == 0
    got = count_owners([unusual])
    assert got["python_gc_tracked_objects"] == 1
    assert not any(got["python_owner_counts"].values())


def test_owner_counts_real_stdlib_types(count_owners):
    from concurrent.futures import Future
    from threading import Thread
    from queue import Queue, PriorityQueue, LifoQueue

    counts = count_owners([Future(), Thread(), Queue(), PriorityQueue(), LifoQueue()])["python_owner_counts"]
    assert (counts["futures"], counts["thread_objects"], counts["queue_objects"]) == (1, 1, 3)
