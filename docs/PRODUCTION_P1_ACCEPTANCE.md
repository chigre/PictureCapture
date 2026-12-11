# P1 production endurance and GPU hardware acceptance

These are separate from the existing three-platform regression gate; do not
report P1 hardware acceptance on a simulated device or after a short run.

## Two-hour production endurance

The Production endurance Actions workflow runs the installed wheel in one
persistent Tk process for at least 120 minutes and eight complete cycles.
Each cycle opens a 12-page high-resolution project, a 128-page / 1,024-marker
project (including parallel PNG publication and pixel checks), a 1,000-page
index, and a 16-page native OCR project. It returns to the control project
and checks source hashes, persisted text, settled GUI ownership and no
orphan crop workers. Synthetic cycle directories are removed after switch.
The test verifies settled RSS against an explicit tolerance (larger of
128 MiB and 25% of the median after warm-up). This is a practical leak
screen, not proof of zero leaks. RSS is the main process only; crop child
peaks are not included. Preserve the complete log and final JSON.

Local Linux run (with Xvfb, English Tesseract and a fixture font installed):

```sh
uv sync --locked --group dev
uv build --wheel
xvfb-run -a uv run --locked python scripts/gui_installed_wheel_smoke.py --endurance-minutes 120
```

Windows/macOS use the same command without xvfb-run, with a usable Tk display
and native Tesseract. The automated two-hour job is Linux only; the other
platforms require their own endurance results for a three-platform claim.

## NVIDIA GPU actual inference

On a real NVIDIA GPU machine, choose the existing locked CUDA profile
compatible with the installed NVIDIA driver and runtime. Example for CUDA
12.6 (not a universal driver recommendation):

```sh
uv sync --locked --no-dev --extra ocr-gpu-cu126
uv run --no-sync python scripts/verify_ocr_environment.py --expect gpu --profile ocr-gpu-cu126
uv run --no-sync python scripts/paddle_gpu_runtime_acceptance.py --device gpu --rounds 32 --output acceptance-gpu
uv run --no-sync python scripts/paddle_gpu_runtime_acceptance.py --device cpu --rounds 32 --output acceptance-cpu
```

Use new output directories for every attempt. Both modes run the same
production OCR channel and synthetic texts in separate processes, using
the same installed runtime, model, font and CPU thread policy. GPU mode
requires a CUDA-capable Paddle build, a visible CUDA device, exact text
recognition, valid boxes/confidence, predictor reuse and positive-duration
kernel events in a profiler trace of warmed OCR itself. Merely detecting a
GPU, allocating VRAM, launching a CUDA API or passing a generic convolution
does not satisfy the gate. A profiler which cannot capture kernel events
fails acceptance; do not replace it with a configuration-only assertion.
The GPU trace is separate from unprofiled timings.

Compare CPU/GPU result.json only when model, text fixtures, font and machine
match. Report warm median, P95 and throughput; don't claim speedup if the
GPU measurement is slower. A small English synthetic workload does not
establish CJK or arbitrary high-resolution dictionary accuracy.
Keep the GPU trace and both JSONs. No real user scan is needed.

No GPU job is launched automatically on self-hosted runners from pull
requests. A trusted maintainer must provide a compatible GPU machine.
