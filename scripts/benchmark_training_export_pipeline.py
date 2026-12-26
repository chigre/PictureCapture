"""Benchmark the complete training exporter against a real project, read-only.

Run in each checkout with the same project, page list and warm-cache conditions.
No exported annotations are written back to the project. Output ZIP and timing
JSON are generated in a fresh temporary staging directory under --output.
"""
from __future__ import annotations

import argparse
import json
import os
from zipfile import ZipFile
from pathlib import Path
import tempfile
from time import perf_counter

from picture_capture.bootstrap.core import build_core_services
from picture_capture.models import AppSettings, project_page_images
from picture_capture.io.formats import pdic_path
from picture_capture.persistence.project_storage import settings_path
from picture_capture.training.export_composed import (
    copy_project_context, export_training_page, make_training_zip, write_training_manifest,
)
try:
    from picture_capture.training.export_session import training_page_session
except ImportError:
    from contextlib import contextmanager
    @contextmanager
    def training_page_session(*_args, **_kwargs):
        yield {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pages", nargs="+", required=True, help="Exact image filenames in the project")
    parser.add_argument("--disable-shared-page", action="store_true",
                        help="A/B control: bypass new page-local snapshot reuse")
    parser.add_argument("--compare-archive", type=Path,
                        help="Require every extracted ZIP member to be byte-identical to this baseline")
    args = parser.parse_args()
    if args.disable_shared_page:
        os.environ["PICTURE_CAPTURE_TRAINING_SHARED_PAGE"] = "0"
    if args.compare_archive and args.compare_archive.resolve() == (args.output / "benchmark_training.zip").resolve():
        parser.error("comparison archive must not be the output archive")
    project = args.project.resolve(strict=True)
    output = args.output.resolve()
    if output.is_relative_to(project):
        parser.error("output must be outside the source project")
    output.mkdir(parents=True, exist_ok=True)
    if len(args.pages) != len(set(args.pages)):
        parser.error("duplicate page names")
    build_core_services()
    settings = AppSettings.from_json(settings_path(project))
    all_pages = project_page_images(project)
    # Derive the UI page index from the actual selected image suffix.
    filtered = [page for page in all_pages if page.suffix.casefold() == settings.image_suffix.casefold()]
    by_name = {page.name: (index, page) for index, page in enumerate(filtered)}
    try:
        pages = [by_name[name] for name in args.pages]
    except KeyError as exc:
        parser.error(f"page not in current project image suffix: {exc}")
    if any(not pdic_path(page).is_file() for _, page in pages):
        parser.error("every selected page needs a saved PDIC")
    # Flat names must remain distinct just like the UI export.
    if len({page.stem.casefold() for _, page in pages}) != len(pages):
        parser.error("colliding page stems")
    records, metrics = [], []
    started = perf_counter()
    with tempfile.TemporaryDirectory(prefix="training-benchmark-", dir=output) as directory:
        staging = Path(directory)
        tick = perf_counter()
        context = copy_project_context(project, staging)
        context_seconds = perf_counter() - tick
        for index, page in sorted(pages):
            tick = perf_counter()
            with training_page_session(page, index) as stages:
                record = export_training_page(page, project, settings, staging, index)
            records.append(record)
            metrics.append({"page": page.name, "seconds": perf_counter()-tick, "stages_seconds": stages})
        tick = perf_counter()
        from picture_capture import __version__
        write_training_manifest(staging, project_name=project.name, settings=settings,
                                pages=records, context_files=context, software_version=__version__)
        manifest_seconds = perf_counter() - tick
        tick = perf_counter()
        archive = make_training_zip(staging, output / "benchmark_training.zip")
        zip_seconds = perf_counter() - tick
    parity = None
    if args.compare_archive:
        with ZipFile(args.compare_archive) as before, ZipFile(archive) as after:
            left, right = set(before.namelist()), set(after.namelist())
            changed = []
            for name in sorted(left & right):
                with before.open(name) as a, after.open(name) as b:
                    while True:
                        first, second = a.read(1024 * 1024), b.read(1024 * 1024)
                        if first != second:
                            changed.append(name)
                            break
                        if not first:
                            break
            parity = {"exact_member_parity": left == right and not changed,
                      "missing": sorted(left-right), "added": sorted(right-left), "changed": changed}
    result = {"pages": metrics, "context_seconds": context_seconds,
              "manifest_seconds": manifest_seconds, "zip_seconds": zip_seconds,
              "total_seconds": perf_counter()-started, "archive_bytes": archive.stat().st_size,
              "shared_page_enabled": os.environ.get("PICTURE_CAPTURE_TRAINING_SHARED_PAGE") != "0",
              "comparison": parity}
    (output / "training_export_timing.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if parity is not None and not parity["exact_member_parity"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
