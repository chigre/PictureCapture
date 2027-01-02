"""Deterministic hardware-policy tests; do not initialize native OCR models."""
from types import SimpleNamespace

import pytest

from picture_capture.runtime import resource_budget as owner


@pytest.mark.parametrize("pages,cpus,memory_mib,expected", [
    (100, 24, 8192, 2), (100, 4, 1536, 2), (100, 4, 1535, 1),
    (100, 2, 8192, 1), (100, 1, 8192, 1), (1, 24, 8192, 1),
    (100, 32, 0, 1),
])
def test_cpu_and_memory_joint_admission(pages, cpus, memory_mib, expected):
    assert owner.tesseract_batch_workers(pages, cpus=cpus,
        memory_bytes=memory_mib * 1048576) == expected


def test_unknown_available_memory_never_enables_two_workers(monkeypatch):
    monkeypatch.setattr(owner, "available_memory_bytes", lambda: None)
    assert owner.tesseract_batch_workers(100, cpus=64) == 1


def test_cpu_budget_respects_affinity_and_visible_ancestor_quota(monkeypatch, tmp_path):
    monkeypatch.setattr(owner.sys, "platform", "linux")
    monkeypatch.setattr(owner.os, "cpu_count", lambda: 32)
    monkeypatch.setattr(owner.os, "process_cpu_count", lambda: 12)
    child = tmp_path / "child"
    child.mkdir()
    (child / "cpu.max").write_text("600000 100000")
    (tmp_path / "cpu.max").write_text("250000 100000")
    monkeypatch.setattr(owner, "_cgroup_v2_directories", lambda: (child, tmp_path))
    assert owner.effective_cpu_count() == 2


def test_worker_thread_hints_and_loaded_opencv_control(monkeypatch):
    calls = []
    monkeypatch.setitem(owner.sys.modules, "cv2", SimpleNamespace(setNumThreads=calls.append))
    keys = ("OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS", "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
            "NUMEXPR_NUM_THREADS", "OPENCV_FOR_THREADS_NUM")
    for key in keys:
        monkeypatch.setenv(key, "32")
    owner.configure_cpu_worker_threads(2)
    assert all(owner.os.environ[key] == "2" for key in keys)
    assert calls == [2]
