"""Strict hardware acceptance for the production PaddleOCR channel.

Run CPU and GPU in separate processes, against the same deterministic
fixture. A GPU configuration or a generic CUDA convolution is NOT a pass:
the warm OCR call itself must emit positive-duration GPU kernel events.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import statistics
import time
from pathlib import Path


def kernel_evidence(events: list[dict]) -> tuple[int, float]:
    """Count actual completed device kernels, not CUDA API launch/memcpy events."""
    durations = [
        float(event["dur"])
        for event in events
        if event.get("ph") == "X"
        and str(event.get("cat", "")).casefold() in {"kernel", "gpu_kernel", "gpu kernel"}
        and isinstance(event.get("dur"), (int, float))
        and math.isfinite(event["dur"])
        and event["dur"] > 0
    ]
    return len(durations), sum(durations)


def _font(size):
    from PIL import ImageFont

    candidates = ["DejaVuSans.ttf", "LiberationSans-Regular.ttf",
                  str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf")]
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    raise RuntimeError("Install a supported scalable fixture font (DejaVu Sans or Arial)")


def _normalize(text):
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "gpu"), default="gpu")
    parser.add_argument("--rounds", type=int, default=32)
    parser.add_argument("--output", type=Path, required=True,
                        help="New output directory for JSON results and GPU trace")
    args = parser.parse_args()
    if not 16 <= args.rounds <= 256:
        parser.error("rounds must be 16..256")
    args.output.mkdir(parents=True, exist_ok=False)
    os.environ["PICTURE_CAPTURE_PADDLE_DEVICE"] = args.device
    os.environ["PICTURE_CAPTURE_PADDLE_MKLDNN"] = "off"
    os.environ["PICTURE_CAPTURE_PADDLE_CPU_THREADS"] = "2"

    from PIL import Image, ImageDraw
    from picture_capture.runtime.windows_gpu import configure_windows_nvidia_dlls
    configure_windows_nvidia_dlls()
    import paddle
    from picture_capture.models import AppSettings
    from picture_capture.ocr_channel import OcrChannelSession, clear_ocr_channel_paddle_engine_cache
    from picture_capture.quality.inference_performance import resolve_inference_policy

    if args.device == "gpu":
        if not paddle.device.is_compiled_with_cuda() or paddle.device.cuda.device_count() < 1:
            raise RuntimeError("GPU acceptance requires a visible real NVIDIA CUDA device")
        paddle.set_device("gpu:0")
        assert paddle.device.get_device().startswith("gpu")
        hardware = paddle.device.cuda.get_device_name(0)
    else:
        paddle.set_device("cpu")
        hardware = platform.processor() or platform.machine()

    policy = resolve_inference_policy()
    if policy.device != args.device:
        raise RuntimeError(f"Unexpected inference device: {policy.device}")
    settings = AppSettings()
    settings.ocr_engine = "paddleocr"
    settings.ocr_language = "eng"
    settings.paddle_language = "en"
    settings.paddle_use_textline_orientation = False
    font = _font(72)
    session = OcrChannelSession(settings)
    times = []
    observed = []

    def recognize(index):
        expected = f"Picture Capture {123 + index}"
        image = Image.new("RGB", (1100, 240), "white")
        try:
            ImageDraw.Draw(image).text((55, 55), expected, font=font, fill="black")
            started = time.perf_counter()
            candidate = session.run_paddle_records(image)
            if args.device == "gpu":
                paddle.device.cuda.synchronize()
            seconds = time.perf_counter() - started
            if candidate.error or _normalize(candidate.text) != _normalize(expected):
                raise RuntimeError(f"OCR mismatch: {expected!r} -> {candidate.text!r}; {candidate.error}")
            if not candidate.records:
                raise RuntimeError("Model returned no text geometry")
            for record in candidate.records:
                x1, y1, x2, y2 = record.box
                assert 0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height
                assert math.isfinite(record.confidence) and 0 <= record.confidence <= 1
            return seconds, _normalize(candidate.text)
        finally:
            image.close()

    try:
        started = time.perf_counter()
        engine = session.get_paddle_engine()
        init_seconds = time.perf_counter() - started
        for index in range(3):
            recognize(index)
        for index in range(args.rounds):
            seconds, text = recognize(index)
            times.append(seconds)
            observed.append(text)
            assert session.get_paddle_engine() is engine, "predictor cache lost"
        kernel_count, kernel_time = 0, 0.0
        if args.device == "gpu":
            # Profile only warmed real OCR calls, not an unrelated GPU test.
            from paddle import profiler
            trace_dir = args.output / "trace"
            trace_dir.mkdir()
            paddle.device.cuda.synchronize()
            with profiler.Profiler(
                targets=[profiler.ProfilerTarget.CPU, profiler.ProfilerTarget.GPU],
                on_trace_ready=profiler.export_chrome_tracing(str(trace_dir)),
            ) as trace:
                for index in range(3):
                    recognize(index)
                    trace.step()
            for path in trace_dir.glob("*.json"):
                events = json.loads(path.read_text(encoding="utf-8"))["traceEvents"]
                count, duration = kernel_evidence(events)
                kernel_count += count
                kernel_time += duration
            if not kernel_count:
                raise RuntimeError("No actual GPU kernel events captured during OCR; GPU acceptance FAILED")
        result = {
            "device": policy.device, "hardware": hardware, "platform": platform.platform(),
            "paddle_version": paddle.__version__, "model_version": settings.paddle_ocr_version,
            "language": settings.paddle_language, "font": str(getattr(font, "path", "")),
            "exact_recognitions": len(observed), "recognized_texts": observed,
            "initialization_seconds": round(init_seconds, 4),
            "warm_p50_seconds": round(statistics.median(times), 6),
            "warm_p95_seconds": round(sorted(times)[math.ceil(.95 * len(times)) - 1], 6),
            "warm_entries_per_second": round(len(times) / sum(times), 3),
            "predictor_reused": True, "gpu_kernel_events": kernel_count,
            "gpu_kernel_total_microseconds": kernel_time,
            "gpu_hardware_verified": args.device == "gpu" and kernel_count > 0,
        }
        (args.output / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, sort_keys=True), flush=True)
    finally:
        clear_ocr_channel_paddle_engine_cache()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
