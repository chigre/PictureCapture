"""Project weighting and incomplete reference template contracts."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from run_existing_marker_batch import _project_metrics, _aggregate
from prepare_existing_marker_reference import template
import run_existing_marker_study as study
from test_existing_marker_study_phase55 import fixture, save, spec


def test_project_equal_weighting():
    def report(project, page, errors):
        rows = [dict(pdic_index=i, id=str(i), word="word", initial_source_xy=[1, i],
                     acceptable_y=[0, 0], initial_y=i, initial_error_px=i,
                     final_error_px=e, cumulative_shift_px=0) for i, e in enumerate(errors)]
        return {"project": project, "page": page, "configurations": [
            {"name": "baseline", "trajectory": {"markers": rows, "termination": "fixed_point",
                "steps": [{"collision_ids": [], "inversion_ids": [], "y": errors}]}}]}
    result = _aggregate([report("large", "1", [0, 0, 0]),
                         report("large", "2", [0]), report("small", "1", [6])],
                        ["baseline"])[0]
    assert result["project_count"] == 2
    assert result["marker_weighted_final_error_px"] == pytest.approx(1.2)
    assert result["page_equal_final_error_px"] == 2
    assert result["project_equal_final_error_px"] == 3
    assert result["project_equal_final_in_range_fraction"] == .5
    assert result["projects"][0]["page_count"] == 2


@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
def test_reference_template_has_no_automatic_labels(tmp_path, transform):
    plan = fixture(tmp_path, transform, "utf-16")
    doc = json.loads(plan.read_bytes())
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    result = template(tmp_path/doc["image"]["path"], tmp_path/doc["pdic"]["path"],
                      project="book", page="001", split="development", transform=transform)
    row = result["markers"][0]
    assert row["word"] == "啁𠯩" and row["pdic_index"] == 0
    assert row["canonical_xy_for_review"] == [15, 32]
    assert row["acceptable_y"] is None and row["line_height"] is None
    assert result["complete_page_reviewed"] is False
    assert result["reviewer"] == "" and result["label_source"] is None
    assert result["image_sha256"] == doc["image"]["sha256"]
    assert result["pdic_sha256"] == doc["pdic"]["sha256"]
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    ref = save(tmp_path/"template.json", result)
    doc["reference"] = spec(ref)
    save(plan, doc)
    with pytest.raises(ValueError, match="complete declared independent"):
        study.run(plan)


@pytest.mark.parametrize("bad", ["empty", "duplicate", "outside"])
def test_invalid_original_pdic_rejected(tmp_path, bad):
    fixture(tmp_path)
    pdic = tmp_path/"page.pdic"
    pdic.write_text({"empty": "", "duplicate": "a#15#32\nb#15#32\n",
                     "outside": "a#130#32\n"}[bad], encoding="utf-8")
    with pytest.raises(ValueError):
        template(tmp_path/"page.png", pdic, project="book", page="001",
                 split="development", transform="identity")
