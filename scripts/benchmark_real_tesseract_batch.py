"""Real-engine, Linux diagnostic for Tesseract transport and page concurrency.

Synthetic English fixtures only; no private scans, mock OCR, or remote service.
The serial arm uses the production existing-PDIC publisher. Parallel arms use
the existing opt-in spawn-safe page worker and route attestation. Four workers
are diagnostic only; this script never changes the GUI's production defaults.
All timing is diagnostic. Exact persisted text, source coordinates, page links,
OCRed bytes and scan hashes are mandatory checks. Sampled aggregate RSS sums
shared pages more than once and is not a measurement of unique memory.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from multiprocessing import get_context
import os
from pathlib import Path
from shutil import copytree, which
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from picture_capture.bootstrap.core import build_core_services
from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
from picture_capture.models import AppSettings, Entry
from picture_capture.ocr.batch_cpu_pool import (
    _canonical_providers, cpu_batch_ocr_page_job, plan_cpu_batch,
)
from picture_capture.ocr.tesseract_subprocess import encode_tesseract_png
from picture_capture.persistence.project_storage import qt_root
from picture_capture.preprocess.page_pixels import normalize_page_rgb

FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
SIZE = (2560, 3600)
WORDS = ("dictionary", "alphabet", "character", "definition", "reference",
         "example", "language", "translation", "reading", "printing",
         "index", "ordinary", "visual", "structure", "analysis", "geometry")


def rss_tree_bytes(pid):
    """Read only this process tree. Do not sample unrelated CI processes."""
    seen, pending, total = set(), [pid], 0
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        proc = Path("/proc") / str(current)
        try:
            statm = (proc / "statm").read_text().split()
            total += int(statm[1]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            continue
        try:
            tasks = list((proc / "task").iterdir())
        except OSError:
            tasks = []
        for task in tasks:
            try:
                pending.extend(int(child) for child in (task / "children").read_text().split())
            except (OSError, ValueError):
                pass
    return total


@contextmanager
def sample_memory():
    stop = Event()
    peak = {"aggregate_peak_rss_bytes": rss_tree_bytes(os.getpid())}
    def sample():
        while not stop.is_set():
            peak["aggregate_peak_rss_bytes"] = max(
                peak["aggregate_peak_rss_bytes"], rss_tree_bytes(os.getpid()))
            stop.wait(.05)
    worker = Thread(target=sample)
    worker.start()
    try:
        yield peak
    finally:
        stop.set()
        worker.join()


def settings_for(executable):
    return AppSettings(
        ocr_engine="tesseract", ocr_language="eng", ocr_executable=executable,
        ocr_replace=False, lowercase_ocr=False, columns=1, manual_x=80,
        column_width=2380, layout_columns_policy="fixed", start_y=80,
        bottom_y=3500, character_height=100, row_padding=10,
        crop_width_percent=100, ordinary_auto_layout=False,
        follow_column_deformation=False, layout_scale_enabled=False,
        profile_header_mode="none", profile_footer_mode="none",
        profile_side_content_mode="none",
    )


def page_rows(index):
    return [(WORDS[(index*8+j) % len(WORDS)], 80, 130+j*220) for j in range(8)]


def links(index):
    return (f"scan{index}", f"scan{index-1}" if index else "@",
            f"scan{index+1}" if index < 3 else "@")


def fixture(root):
    root.mkdir()
    qt_root(root).mkdir(parents=True, exist_ok=True)
    font = ImageFont.truetype(str(FONT), 60)
    for index in range(4):
        page = root / f"scan{index}.png"
        indexed = index % 2 == 1
        with Image.new("P" if indexed else "RGB", SIZE, 0 if indexed else "white") as scan:
            if indexed:
                scan.putpalette([255, 255, 255, 0, 0, 0])
            pen = ImageDraw.Draw(scan)
            for word, x, y in page_rows(index):
                pen.text((x+20, y+8), word, font=font, fill=1 if indexed else "black")
            scan.save(page, **({"transparency": 0} if indexed else {}))
        rows = [Entry("unread", x, y) for _, x, y in page_rows(index)]
        write_pdic(pdic_path(page), rows, SIZE[0], links(index))
        assert [(entry.x, entry.y) for entry in read_pdic(pdic_path(page))] == [
            (x, y) for _, x, y in page_rows(index)]


def batch_trial(root, original, settings, workers):
    copytree(original, root)
    pages = tuple(root / f"scan{i}.png" for i in range(4))
    providers = _canonical_providers()
    hashes = [sha256(page.read_bytes()).digest() for page in pages]
    if workers > 1:
        routes = plan_cpu_batch(pages, tuple(range(4)), root, settings, providers,
                                flag="1", cpus=os.process_cpu_count() or 1)
        assert routes is not None, "production CPU route rejected benchmark fixture"
    with sample_memory() as peak:
        started = perf_counter()
        if workers == 1:
            results = [providers["process_existing_pdic_page"](
                page, i, root, settings, [], links(i), deps=providers,
            ) for i, page in enumerate(pages)]
        else:
            with ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn")) as executor:
                futures = [executor.submit(cpu_batch_ocr_page_job,
                    routes[i], i, root, settings, [], links(i)) for i in range(4)]
                results = [future.result() for future in futures]
        elapsed = perf_counter() - started
    assert results == [8] * 4
    assert [sha256(page.read_bytes()).digest() for page in pages] == hashes
    signatures = []
    for i, page in enumerate(pages):
        pdic = pdic_path(page)
        rows = read_pdic(pdic)
        assert [(entry.word, entry.x, entry.y) for entry in rows] == page_rows(i)
        assert all((entry.current_page, entry.previous_page, entry.next_page) == links(i)
                   for entry in rows)
        ocred = qt_root(root) / f"{page.stem}.OCRed"
        signatures.append((pdic.read_bytes(), ocred.read_bytes()))
    return {"workers": workers, "seconds": elapsed, "entries": sum(results), **peak}, signatures


def transport_trials(executable):
    font = ImageFont.truetype(str(FONT), 45)
    rng = np.random.default_rng(20261221)
    bands = []
    for _ in range(2):
        with Image.fromarray(rng.integers(239, 256, (1100, 900), dtype=np.uint8)) as gray:
            band = gray.convert("RGB")
        for j in range(12):
            ImageDraw.Draw(band).text((35, 20+j*84), f"dictionary example {j+1}",
                                      font=font, fill="black")
        bands.append(band)
    records, expected = [], None
    try:
        for optimized in (False, True, True, False):
            start = perf_counter()
            payloads = []
            for band in bands:
                # Only the historical transport encoder is substituted in
                # the reference. Both arms invoke the real native CLI.
                if optimized:
                    payload = encode_tesseract_png(
                        band, normalize_rgb=normalize_page_rgb, buffer_factory=BytesIO)
                else:
                    with normalize_page_rgb(band) as rgb, BytesIO() as output:
                        rgb.save(output, format="PNG")
                        payload = output.getvalue()
                payloads.append(payload)
            encoding = perf_counter() - start
            output = [subprocess.run(
                [executable, "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
                input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                check=True, timeout=120, env=dict(os.environ, OMP_THREAD_LIMIT="1"),
            ).stdout for payload in payloads]
            elapsed = perf_counter() - start
            if expected is None:
                expected = output
                assert all(b"dictionary" in result for result in expected)
            else:
                assert output == expected, "Tesseract TSV transport output changed"
            row = {"optimized": optimized, "encoding_seconds": encoding,
                   "seconds": elapsed, "input_bytes": sum(map(len, payloads))}
            records.append(row)
            print(json.dumps({"transport_trial": row}), flush=True)
    finally:
        for band in bands:
            band.close()
    return {"exact_tsv_parity": True, "trials": records}


def main():
    executable = which("tesseract")
    if not executable:
        raise RuntimeError("Tesseract must be installed for the real-engine benchmark")
    assert FONT.is_file()
    build_core_services()
    print(json.dumps({"tesseract_version": subprocess.check_output(
        [executable, "--version"], text=True).splitlines()[0],
        "available_cpus": os.process_cpu_count()}), flush=True)
    print(json.dumps({"transport_benchmark": transport_trials(executable)}), flush=True)
    available = os.process_cpu_count() or 1
    arms = [1] + [n for n in (2, 4) if n <= available]
    trials = []
    expected = None
    with TemporaryDirectory(prefix="picture-capture-ocr-benchmark-") as temporary:
        root = Path(temporary).resolve()
        original = root / "fixture"
        fixture(original)
        settings = settings_for(executable)
        for index, workers in enumerate(arms + arms[::-1]):
            row, outputs = batch_trial(root / f"trial-{index}", original, settings, workers)
            if expected is None:
                expected = outputs
            else:
                assert outputs == expected, "PDIC/OCRed publication parity failed"
            trials.append(row)
            print(json.dumps({"ocr_batch_trial": row}), flush=True)
    summary = [{"workers": workers,
                "seconds": median(row["seconds"] for row in trials if row["workers"] == workers),
                "aggregate_peak_rss_mib": max(row["aggregate_peak_rss_bytes"] for row in trials
                                             if row["workers"] == workers)/1048576}
               for workers in arms]
    print(json.dumps({"ocr_batch_benchmark": {
        "synthetic": True, "source_size": SIZE, "pages_per_trial": 4,
        "entries_per_trial": 32, "exact_publication_parity": True,
        "source_images_unchanged": True, "summary": summary,
        "rss": "sampled aggregate RSS including parent, spawned workers and engine children",
    }}), flush=True)


if __name__ == "__main__":
    main()
