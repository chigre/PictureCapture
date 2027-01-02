"""Current training diagnostics use the same archived pixels as v2."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture.models import AppSettings
from picture_capture.training import export_v3 as v3
from picture_capture.training import export_page_understanding as understanding


@pytest.mark.parametrize("captured", [False, True])
def test_composed_training_layers_keep_archived_pixels_and_live_section_path(tmp_path, monkeypatch, captured):
    page = tmp_path / "source.png"
    with Image.new("RGB", (12, 18), "white") as im:
        im.save(page)
    stage = tmp_path / "stage"
    observed = []
    sections = []

    def base(page, project, settings, staging, index):
        (staging / "images").mkdir(parents=True)
        (staging / "annotations").mkdir()
        shutil.copy2(page, staging / "images/source.png")
        (staging / "annotations/source.json").write_text(
            '{"ground_truth_lines":[]}', encoding="utf-8")
        with Image.new("RGB", (25, 29), "red") as im:
            im.save(page)
        return {"page":page.name, "image":"images/source.png",
                "annotation":"annotations/source.json", "ground_truth_count":0}

    def observe(tag, im):
        observed.append((tag, im.size, im.getpixel((0,0))))

    def read_sections(source):
        assert Path(source) == page
        sections.append(source)
        return ["original-section"]

    def geometry(im, settings):
        observe("geometry", im)
        return SimpleNamespace()

    def ordinary(im, settings, **kwargs):
        observe("ordinary", im)
        assert settings.detection_method == "left_edge"
        assert kwargs["page_sections"] == ["original-section"]
        return [], SimpleNamespace()

    def design(im, settings, **kwargs):
        observe("design", im)
        assert kwargs["page_sections"] == ["original-section"]
        return SimpleNamespace(layout={})

    def understand(im, settings, **kwargs):
        observe("understanding", im)
        assert kwargs["page_sections"] == ["original-section"]
        return SimpleNamespace(role_model="other", generic_body_indent_reliable=False)

    monkeypatch.setattr(v3, "read_page_sections", read_sections)
    monkeypatch.setattr(v3, "effective_page_settings", lambda settings, *_: settings)
    monkeypatch.setattr(v3, "page_template_analysis_image", lambda im, *_: im)
    monkeypatch.setattr(v3, "derive_geometry", geometry)
    monkeypatch.setattr(v3, "detect_entries", ordinary)
    monkeypatch.setattr(v3, "detect_entries_from_page_design", design)
    monkeypatch.setattr(v3, "explicit_physical_layout_ops", lambda: None)
    monkeypatch.setattr(v3, "layout_diagnostics", lambda _: {})
    monkeypatch.setattr(v3, "load_automatic_baseline",
                        lambda _: {"captured_at_utc":"historic"} if captured else {})
    monkeypatch.setattr(v3, "_captured_rows", lambda *_: [])
    monkeypatch.setattr(v3, "_entry_rows", lambda *_, **kw: [])
    widths = []
    def write_baseline(path, rows, width, name):
        widths.append(width)
        path.write_text("", encoding="utf-8")
    monkeypatch.setattr(v3, "_write_baseline_pdic", write_baseline)
    monkeypatch.setattr(understanding, "read_page_sections", read_sections)
    monkeypatch.setattr(understanding, "mask_large_illustrations_for_layout",
        lambda im, *_a, **_kw: (im, SimpleNamespace(detected=0, masked=0,
            rejected_small=0, rejected_headlike=0)))
    monkeypatch.setattr(understanding, "understand_composed_page", understand)
    monkeypatch.setattr(understanding, "page_understanding_diagnostics", lambda _: {})
    monkeypatch.setattr(understanding, "generic_entry_candidates", lambda _: [])
    monkeypatch.setattr(understanding, "write_training_unified_layout_diagnostic",
        lambda *args: {"json":"diagnostics/test.json", "available":True})

    export = understanding.build_export_training_page_with_understanding(
        v3.build_export_training_page(base))
    record = export(page, tmp_path, AppSettings(), stage, 2)
    tags = ["geometry", "design", "understanding"] if captured else [
        "geometry", "ordinary", "design", "understanding"]
    assert observed == [(tag, (12,18), (255,255,255)) for tag in tags]
    assert len(sections) == (2 if captured else 3)
    assert widths == [12]
    annotation = json.loads((stage / record["annotation"]).read_text(encoding="utf-8"))
    expected = "captured_at_automatic_draw" if captured else "recomputed_at_export"
    assert annotation["automatic_baseline"]["provenance"] == expected
    assert annotation["page_understanding_diagnostics"]["generic_block_role_model"]["entry_candidate_count"] == 0
    with Image.open(page) as current:
        assert current.size == (25,29)
