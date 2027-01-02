"""Balanced production SW/WW crop export A/B on synthetic high-resolution scans.

The reference uses the original public detached geometry path. The candidate
uses the exact production entrypoints. No crop, geometry, transaction or
serialization algorithms are mocked. Only the two new optimization switches
and the historical decoder adapter are selected for the reference path.
Absolute timing is diagnostic; byte/record parity is a hard check.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from PIL import Image, ImageDraw

from picture_capture.bootstrap.core import build_core_services
from picture_capture import processing_core as core
from picture_capture.crop import single_line_export
from picture_capture.crop.auxiliary_lines import AuxiliaryLine, write_auxiliary_lines
from picture_capture.geometry import page_runtime_context
from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
from picture_capture.models import AppSettings, Entry
from picture_capture.persistence.project_storage import qt_root


SIZE = (2560, 3600)
PAGES = ("rgb.png", "indexed.png")


def fixture(root):
    root.mkdir()
    settings = AppSettings(
        columns=2, manual_x=80, column_width=1120, gutter=160,
        character_height=90, row_padding=10, start_y=80,
        crop_to_bottom_y=True, bottom_y=3500, ordinary_auto_layout=False,
        follow_column_deformation=False, profile_header_mode="none",
        profile_footer_mode="none", profile_side_content_mode="none",
        layout_mask_illustrations=False,
    )
    for index, name in enumerate(PAGES):
        path = root / name
        rows = []
        with Image.new("P" if index else "RGB", SIZE, 0 if index else "white") as scan:
            if index:
                scan.putpalette([255, 255, 255, 0, 0, 0])
            pen = ImageDraw.Draw(scan)
            for col, x in enumerate((80, 1360)):
                for j, y in enumerate(range(160, 3200, 190)):
                    rows.append(Entry(f"word-{col}-{j:02d}", x, y))
                    for dx in range(0, 920, 100):
                        pen.rectangle((x+dx, y+12, x+dx+60, y+65),
                                      fill=1 if index else "black")
            scan.save(path, **({"transparency": 0} if index else {}))
        write_pdic(pdic_path(path), rows, SIZE[0], (path.name, "@", "@"))
        assert len(read_pdic(pdic_path(path))) == len(rows)
        write_auxiliary_lines(path, [AuxiliaryLine(80, 260), AuxiliaryLine(1360, 640)])
    return settings


def digest_tree(root):
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def run_trial(root, fixture_root, settings, optimized):
    project = root / "project"
    copytree(fixture_root, project)
    before = digest_tree(project)
    sw_dir, ww_dir = root / "SW", root / "WW"
    sw_dir.mkdir()
    ww_dir.mkdir()
    calls = {"context": 0}
    original_context = page_runtime_context.page_geometry_context

    def counted_context(*args, **kwargs):
        calls["context"] += 1
        return original_context(*args, **kwargs)

    sw_records, ww_records, sw_times, ww_times = [], [], [], []
    with ExitStack() as stack:
        stack.enter_context(patch.object(page_runtime_context, "page_geometry_context", counted_context))
        if not optimized:
            stack.enter_context(patch.object(
                core, "_single_line_geometry_provider", lambda: core._page_geometry_context))
            stack.enter_context(patch.object(core, "_native_crop_geometry_enabled", lambda: False))
            def old_decode(opened, normalizer):
                result = None
                try:
                    result = normalizer(opened)
                    return result
                finally:
                    if result is not opened:
                        opened.close()
            stack.enter_context(patch.object(single_line_export, "normalize_owned_decoder_rgb", old_decode))

        for index, name in enumerate(PAGES):
            page = project / name
            entries = read_pdic(pdic_path(page))
            # One fixed and one pixel-following geometry case, identical in
            # both arms. Include a transparent indexed high-resolution page.
            selected = replace(settings, follow_column_deformation=bool(index))
            tick = perf_counter()
            sw = core.split_single_lines(
                page, entries, selected, sw_dir, profile_page_index=index,
                write_manifest=False)
            sw_times.append(perf_counter() - tick)
            sw_records.extend(asdict(row) for row in sw)
            tick = perf_counter()
            ww = core.split_whole_entries(
                page, entries, selected, ww_dir, profile_page_index=index,
                integrate_illustrations=False)
            ww_times.append(perf_counter() - tick)
            ww_records.extend(asdict(row) for row in ww)

    assert sw_records and ww_records
    assert all((sw_dir / row["filename"]).is_file() for row in sw_records)
    assert all((ww_dir / row["filename"]).is_file() for row in ww_records)
    after = digest_tree(project)
    assert all(after.get(k) == v for k, v in before.items()), "input project files changed"
    plans = digest_tree(qt_root(project) / "CropPlan")
    assert len(plans) == len(PAGES), "each page must publish its exact crop plan"
    outputs = {"sw": digest_tree(sw_dir), "ww": digest_tree(ww_dir), "plans": plans,
               "sw_records": sw_records, "ww_records": ww_records}
    return {"optimized": optimized, "sw_seconds": sum(sw_times),
            "ww_seconds": sum(ww_times), "seconds": sum(sw_times)+sum(ww_times),
            "page_geometry_contexts": calls["context"], "sw_records": len(sw_records),
            "ww_records": len(ww_records)}, outputs


def main():
    build_core_services()
    with TemporaryDirectory(prefix="picture-capture-crop-benchmark-") as temporary:
        root = Path(temporary)
        settings = fixture(root / "fixture")
        expected = None
        trials = []
        for i, optimized in enumerate((False, True, True, False)):
            trial, outputs = run_trial(root / f"trial-{i}", root / "fixture", settings, optimized)
            if expected is None:
                expected = outputs
            else:
                assert outputs == expected, "crop output/coordinate/manifest/plan parity failed"
            trials.append(trial)
            print(json.dumps({"crop_trial": i, **trial}, ensure_ascii=False), flush=True)
        result = {}
        for enabled in (False, True):
            selected = [row for row in trials if row["optimized"] == enabled]
            result["candidate" if enabled else "baseline"] = {
                key: median(row[key] for row in selected)
                for key in ("sw_seconds", "ww_seconds", "seconds", "page_geometry_contexts")
            }
        print(json.dumps({"crop_benchmark": {
            "synthetic": True, "source_size": SIZE, "pages_per_trial": len(PAGES),
            "trials": len(trials), "exact_output_parity": True,
            "source_files_unchanged": True, **result,
        }}), flush=True)


if __name__ == "__main__":
    main()
