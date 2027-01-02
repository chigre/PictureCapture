"""Hardware evidence gate rejects API launches, copies and empty traces."""
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
kernel_evidence = runpy.run_path(str(ROOT / "scripts/paddle_gpu_runtime_acceptance.py"))["kernel_evidence"]


def test_device_preference_and_api_calls_do_not_count_as_gpu_execution():
    assert kernel_evidence([
        {"ph": "X", "cat": "Runtime", "name": "cudaLaunchKernel", "dur": 10},
        {"ph": "X", "cat": "Memcpy", "dur": 20},
        {"ph": "M", "cat": "Kernel", "dur": 50},
        {"ph": "X", "cat": "Kernel", "dur": 0},
        {"ph": "X", "cat": "Kernel", "dur": float("nan")},
    ]) == (0, 0)


def test_completed_kernel_trace_is_counted():
    assert kernel_evidence([
        {"ph": "X", "cat": "Kernel", "dur": 12.5},
        {"ph": "X", "cat": "gpu_kernel", "dur": 8},
        {"ph": "X", "cat": "Runtime", "dur": 100},
    ]) == (2, 20.5)
