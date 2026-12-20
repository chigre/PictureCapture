"""Balanced, read-only full training-export A/B on generated high-resolution pages.

This exercises the production exporter, not isolated mocked image operations.
Timing is diagnostic (no machine-dependent wall-time threshold). Exact archive
member parity and preservation of the source project are mandatory.
"""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image, ImageDraw

from picture_capture.bootstrap.core import build_core_services
from picture_capture.models import AppSettings, Entry
from picture_capture.io.formats import pdic_path, write_pdic
from picture_capture.training.baseline import save_automatic_baseline, baseline_path_for_pdic
from picture_capture.training.export_composed import export_training_page, write_training_manifest, make_training_zip
from picture_capture.training.export_session import training_page_session
from picture_capture.training import page_pixels
from picture_capture.preprocess import analysis_image
from picture_capture.design import layout_policy
from picture_capture.layout import physical_indent, detector_legacy
from picture_capture.layout.core_understanding import clear_layout_understanding_cache


def files_digest(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def make_fixture(project, scale):
    project.mkdir()
    settings = AppSettings(
        detection_method="left_edge", ocr_language="chi_sim",
        columns=2, manual_x=20*scale, column_width=270*scale, gutter=35*scale,
        character_height=22*scale, row_padding=8*scale, start_y=20*scale,
        ordinary_auto_layout=False, layout_mask_illustrations=False,
        analysis_denoise_enabled=True, analysis_denoise_strength="auto",
    )
    pages = []
    for index in range(2):
        path = project / f"scan{index}.png"
        with Image.new("RGB", (640*scale, 900*scale), "white") as image:
            pen = ImageDraw.Draw(image)
            for y in range(40, 820, 42):
                for x in range(25 if y % 3 else 45, 275, 24):
                    pen.rectangle((x*scale, y*scale, (x+13)*scale, (y+20)*scale), fill="black")
                for x in range(330, 580, 24):
                    pen.rectangle((x*scale, y*scale, (x+13)*scale, (y+20)*scale), fill="black")
            # Include sparse scan noise so the denoise path is exercised.
            for x, y in ((12, 55), (300, 228), (600, 700)):
                pen.point((x*scale, y*scale), fill="black")
            image.save(path)
        target = pdic_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        entries = [Entry("甲", 20*scale, 38*scale), Entry("乙", 325*scale, 80*scale)]
        write_pdic(target, entries, 640*scale, (path.name, "@", "@"))
        if index == 0:
            save_automatic_baseline(target, entries, 640*scale, (path.name, "@", "@"))
        else:
            baseline_path_for_pdic(target).unlink(missing_ok=True)
        pages.append(path)
    return pages, settings


def run(root, project, pages, settings, label, shared):
    stage = root / label
    stage.mkdir()
    clear_layout_understanding_cache()
    records, timings = [], []
    started = perf_counter()
    with patch.dict(os.environ, {"PICTURE_CAPTURE_TRAINING_SHARED_PAGE": "1" if shared else "0"}), ExitStack() as stack:
        decode = stack.enter_context(patch.object(page_pixels, "normalize_owned_decoder_rgb",
                                                  wraps=page_pixels.normalize_owned_decoder_rgb))
        denoise = stack.enter_context(patch.object(analysis_image, "adaptive_speck_remove_mask",
                                                   wraps=analysis_image.adaptive_speck_remove_mask))
        physical = stack.enter_context(patch.object(layout_policy, "_RAW_INFER_DICTIONARY_PAGE_LAYOUT",
                                                     wraps=layout_policy._RAW_INFER_DICTIONARY_PAGE_LAYOUT))
        projection = stack.enter_context(patch.object(
            physical_indent, "_projection_line_runs_from_counts",
            wraps=physical_indent._projection_line_runs_from_counts,
        ))
        # Wrapping the owned decoder, not normalize_page_rgb, leaves the
        # production identity guard intact. Mock call histories are reset per
        # page to avoid retaining full-resolution images/arrays across pages.
        estimate = stack.enter_context(patch.object(
            detector_legacy, "_projection_layout_from_gray",
            wraps=detector_legacy._projection_layout_from_gray,
        ))
        counts = {"staged_decodes": 0, "denoise_runs": 0, "physical_inferences": 0,
                  "projection_core_runs": 0, "projection_estimate_runs": 0}
        for index, page in enumerate(pages):
            tick = perf_counter()
            with training_page_session(page, index) as stages:
                record = export_training_page(page, project, settings, stage, index)
            assert record["unified_layout_diagnostic_available"], record
            records.append(record)
            timings.append({"page": page.name, "seconds": perf_counter()-tick,
                            "stages_seconds": dict(stages)})
            for name, probe in (("staged_decodes", decode), ("denoise_runs", denoise),
                                ("physical_inferences", physical),
                                ("projection_core_runs", projection),
                                ("projection_estimate_runs", estimate)):
                counts[name] += probe.call_count
                probe.reset_mock()
        write_training_manifest(stage, project_name="synthetic", settings=settings,
                                pages=records, context_files=[], software_version="benchmark")
        tick = perf_counter()
        archive = make_training_zip(stage, root / (label+".zip"))
        zip_seconds = perf_counter()-tick
        elapsed = perf_counter()-started
    with ZipFile(archive) as packed:
        assert packed.testzip() is None
        digest = {name: hashlib.sha256(packed.read(name)).hexdigest() for name in packed.namelist()}
    return {"shared": shared, "seconds": elapsed, "zip_seconds": zip_seconds,
            "pages": timings, "calls": counts, "archive_bytes": archive.stat().st_size}, digest


def main():
    build_core_services()
    with TemporaryDirectory(prefix="training-shared-benchmark-") as tmp:
        root = Path(tmp)
        pages, settings = make_fixture(root/"project", scale=4)
        source = files_digest(root/"project")
        rows = []
        expected = None
        for i, shared in enumerate((False, True, True, False)):
            result, digest = run(root, root/"project", pages, settings, f"trial{i}", shared)
            if expected is None:
                expected = digest
            else:
                assert digest == expected, "training package member bytes changed"
            assert source == files_digest(root/"project"), "source project changed"
            rows.append(result)
            print(json.dumps({"training_trial": i, **result}, ensure_ascii=False), flush=True)
        baseline = median(r["seconds"] for r in rows if not r["shared"])
        candidate = median(r["seconds"] for r in rows if r["shared"])
        print(json.dumps({"training_benchmark": {"source_size": [2560,3600],
            "pages_per_trial": len(pages), "trials": len(rows), "baseline_seconds": baseline,
            "candidate_seconds": candidate, "speedup": baseline/max(candidate, 1e-9),
            "exact_member_parity": True, "source_unchanged": True}}), flush=True)
    clear_layout_understanding_cache()


if __name__ == "__main__":
    main()
