"""End-to-end training-package parity with the new shared-page scope on/off.

Use real pixel, Layout, ordinary marker and export code, not mocked detectors.
Synthetic data avoids committing private dictionary scans or requiring OCR.
"""
from pathlib import Path
from zipfile import ZipFile
import json

import pytest
from PIL import Image, ImageDraw

from picture_capture.models import AppSettings, Entry
from picture_capture.io.formats import pdic_path, write_pdic
from picture_capture.training.baseline import save_automatic_baseline, baseline_path_for_pdic
from picture_capture.training.export_composed import (
    export_training_page, write_training_manifest, make_training_zip,
)
from picture_capture.layout.core_understanding import clear_layout_understanding_cache


@pytest.mark.parametrize("historical", [True, False])
def test_full_training_export_shared_page_exact_members(tmp_path, monkeypatch, historical):
    project = tmp_path / "project"
    project.mkdir()
    page = project / "sample.png"
    with Image.new("RGB", (640, 900), "white") as image:
        pen = ImageDraw.Draw(image)
        for y in range(40, 820, 42):
            for x in range(25 if y % 3 else 45, 275, 24):
                pen.rectangle((x, y, x+13, y+20), fill="black")
            for x in range(330, 580, 24):
                pen.rectangle((x, y, x+13, y+20), fill="black")
        image.save(page)
    settings = AppSettings(
        detection_method="left_edge", ocr_language="chi_sim",
        columns=2, manual_x=20, column_width=270, gutter=35,
        character_height=22, row_padding=8, start_y=20,
        ordinary_auto_layout=False, layout_mask_illustrations=False,
        analysis_denoise_enabled=False,
    )
    target = pdic_path(page)
    target.parent.mkdir(parents=True, exist_ok=True)
    entries = [Entry("甲", 20, 38), Entry("乙", 325, 80)]
    write_pdic(target, entries, 640, (page.name, "@", "@"))
    if historical:
        save_automatic_baseline(target, entries, 640, (page.name, "@", "@"))
    else:
        baseline_path_for_pdic(target).unlink(missing_ok=True)
    before_source = {p.relative_to(project): p.read_bytes()
                     for p in project.rglob("*") if p.is_file()}

    def run(label, enabled):
        monkeypatch.setenv("PICTURE_CAPTURE_TRAINING_SHARED_PAGE", "1" if enabled else "0")
        clear_layout_understanding_cache()
        stage = tmp_path / label
        stage.mkdir()
        record = export_training_page(page, project, settings, stage, 0)
        assert record["unified_layout_diagnostic_available"], record
        annotation = json.loads((stage / record["annotation"]).read_text(encoding="utf-8"))
        assert "error" not in annotation["page_design_diagnostics"], annotation["page_design_diagnostics"]
        assert "error" not in annotation["page_understanding_diagnostics"], annotation["page_understanding_diagnostics"]
        assert annotation["automatic_baseline"]["provenance"] == (
            "captured_at_automatic_draw" if historical else "recomputed_at_export")
        write_training_manifest(stage, project_name="fixture", settings=settings,
                                pages=[record], context_files=[], software_version="parity")
        result = make_training_zip(stage, tmp_path / (label + ".zip"))
        with ZipFile(result) as archive:
            assert archive.testzip() is None
            return {name: archive.read(name) for name in archive.namelist()}

    try:
        independent = run("independent", False)
        shared = run("shared", True)
        assert independent.keys() == shared.keys()
        for name in independent:
            assert independent[name] == shared[name], name
        assert before_source == {p.relative_to(project): p.read_bytes()
                                 for p in project.rglob("*") if p.is_file()}
    finally:
        clear_layout_understanding_cache()
