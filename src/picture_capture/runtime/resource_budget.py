"""Conservative machine-local admission and child-native thread hints.

This module has no model imports, GUI calls, persistent changes or third-party
dependencies. CPU affinity and cgroup-v2 quotas reduce the logical CPU budget;
memory is an admission estimate, not a process memory guarantee. A missing
memory witness keeps the experimentally enabled OCR route at one worker.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys


_MIB = 1024 * 1024
# Complete 9.2-Mpixel page benchmark: two workers peaked at 424 MiB aggregate
# RSS; four peaked at 690 MiB. Allow substantial headroom for larger scans,
# decoders and page geometry. This is deliberately NOT a claim of a hard cap.
_OCR_WORKER_ALLOWANCE = 512 * _MIB
_GUI_RESERVE = 512 * _MIB
NATIVE_THREAD_ENV_KEYS = (
    "OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS", "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS", "OPENCV_FOR_THREADS_NUM",
)


def _cgroup_v2_directories():
    root = Path("/sys/fs/cgroup")
    try:
        lines = Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
        group = next(line.split(":", 2)[2] for line in lines if line.startswith("0::"))
        directory = root / group.lstrip("/")
        if not directory.resolve().is_relative_to(root.resolve()):
            return ()
        return tuple(p for p in (directory, *directory.parents)
                     if p == root or p.is_relative_to(root))
    except (OSError, StopIteration, ValueError):
        return (root,)


def _read_limit(path):
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return ""


def effective_cpu_count():
    """Respect process affinity and, where visible, cgroup-v2 CPU quota."""
    host = os.cpu_count() or 1
    getter = getattr(os, "process_cpu_count", os.cpu_count)
    count = min(host, getter() or host)
    if sys.platform.startswith("linux"):
        for directory in _cgroup_v2_directories():
            values = _read_limit(directory / "cpu.max").split()
            if len(values) == 2 and values[0] != "max":
                try:
                    quota, period = map(int, values)
                    if quota > 0 and period > 0:
                        count = min(count, max(1, quota // period))
                except ValueError:
                    pass
    return max(1, count)


def available_memory_bytes():
    """Available physical memory, additionally bounded by visible cgroup v2.

    Do not assume total installed RAM is free. An unsupported or failed
    probe returns None rather than enabling more concurrency.
    """
    available = None
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
                if line.startswith("MemAvailable:"):
                    available = int(line.split()[1]) * 1024
                    break
        except (OSError, ValueError, IndexError):
            return None
        for directory in _cgroup_v2_directories():
            limit = _read_limit(directory / "memory.max")
            if limit and limit != "max":
                try:
                    current = int(_read_limit(directory / "memory.current"))
                    remaining = max(0, int(limit) - current)
                except ValueError:
                    return None
                available = remaining if available is None else min(available, remaining)
    elif sys.platform == "win32":
        try:
            import ctypes
            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong) for name in
                    ("total_phys", "avail_phys", "total_page", "avail_page",
                     "total_virtual", "avail_virtual", "avail_extended")
                ]
            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                available = int(status.avail_phys)
        except (AttributeError, OSError, ValueError):
            return None
    return available if available is not None and available >= 0 else None


def tesseract_batch_workers(page_count, *, cpus=None, memory_bytes=None):
    """One or two isolated Tesseract page workers, each one engine thread.

    Reserve one logical CPU for the GUI when possible. The measured fourth
    worker has diminishing speedup and much greater memory cost. Do not
    promote it merely because a workstation has many logical cores.
    """
    cpu_budget = effective_cpu_count() if cpus is None else max(1, int(cpus))
    memory = available_memory_bytes() if memory_bytes is None else memory_bytes
    memory_budget = (max(1, (memory - _GUI_RESERVE) // _OCR_WORKER_ALLOWANCE)
                     if memory is not None else 1)
    return max(1, min(2, int(page_count), max(1, cpu_budget - 1), memory_budget))


def configure_cpu_worker_threads(threads):
    """Apply only inside a dedicated CPU child, BEFORE model construction.

    Tesseract subprocesses inherit OMP_THREAD_LIMIT. Paddle's explicit
    cpu_threads remains authoritative for its predictors. BLAS/OpenMP
    environment variables are hints for libraries loaded later, not
    guaranteed retroactive limits on libraries already initialized by spawn.
    OpenCV, if already imported, has an explicit thread setter.
    """
    value = str(max(1, int(threads)))
    for key in NATIVE_THREAD_ENV_KEYS:
        os.environ[key] = value
    cv2 = sys.modules.get("cv2")
    if cv2 is not None and callable(getattr(cv2, "setNumThreads", None)):
        cv2.setNumThreads(int(value))
