"""Paired multi-page development diagnostic using synthetic PDIC and scans."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_existing_marker_batch as batch
from test_existing_marker_study_phase55 import fixture, save, spec


def make_batch(tmp_path, *, duplicate_image=False):
    pages = []
    for n in range(2):
        root = tmp_path/str(n)
        root.mkdir()
        child = fixture(root, "identity" if n == 0 or duplicate_image else "mirror_x")
        doc = json.loads(child.read_bytes())
        ref = root/doc["reference"]["path"]
        review = json.loads(ref.read_bytes())
        review["project"] = f"book{n}"
        save(ref, review)
        doc["reference"] = spec(ref)
        save(child, doc)
        pages.append({"project": f"book{n}", "page": "001",
                      "plan": {**spec(child), "path": f"{n}/plan.json"}})
    return save(tmp_path/"batch.json", {
        "format": "picture-capture-existing-marker-batch-v1",
        "revision": doc["revision"], "max_steps": doc["max_steps"],
        "configurations": doc["configurations"], "pages": pages,
    })


def test_paired_pages_and_summary(tmp_path):
    plan = make_batch(tmp_path)
    report = batch.run(plan)
    assert report["complete"] and report["attempted"] == 2 and report["failed"] == 0
    base, variant = report["evaluation"]
    assert base["name"] == "baseline" and base["markers"] == 2
    assert base["first_in_range"] == base["final_in_range"] == 2
    assert base["marker_weighted_final_error_px"] == 0
    assert variant["first_in_range"] == variant["final_in_range"] == 0
    assert variant["worsened_vs_baseline_final"] == 2
    assert variant["page_equal_final_error_px"] == 1
    assert variant["termination_counts"]["fixed_point"] == 2


@pytest.mark.parametrize("fault", ["changed_child", "changed_pdic", "duplicate_image",
                                    "contract", "identity"])
def test_failed_page_retained_without_summary(tmp_path, fault):
    plan = make_batch(tmp_path, duplicate_image=fault == "duplicate_image")
    manifest = json.loads(plan.read_bytes())
    child = tmp_path/"1/plan.json"
    if fault == "changed_child":
        child.write_bytes(child.read_bytes() + b" ")
    elif fault == "changed_pdic":
        pdic = tmp_path/"1/page.pdic"
        pdic.write_bytes(pdic.read_bytes() + b" ")
    elif fault == "contract":
        doc = json.loads(child.read_bytes())
        doc["max_steps"] = 3
        save(child, doc)
        manifest["pages"][1]["plan"]["sha256"] = spec(child)["sha256"]
        save(plan, manifest)
    elif fault == "identity":
        manifest["pages"][1]["project"] = "wrong"
        save(plan, manifest)
    report = batch.run(plan)
    assert not report["complete"] and report["attempted"] == 2 and report["failed"] == 1
    assert report["evaluation"] is None
    assert [a["status"] for a in report["attempts"]] == ["success", "failed"]
    assert report["attempts"][1]["error"]


def test_duplicate_declared_page_rejected(tmp_path):
    plan = make_batch(tmp_path)
    doc = json.loads(plan.read_bytes())
    doc["pages"][1]["project"] = doc["pages"][0]["project"]
    save(plan, doc)
    with pytest.raises(ValueError, match="duplicate declared page"):
        batch.run(plan)


def test_collision_first_step_uses_last_accepted_position():
    row = dict(pdic_index=0, id="a", word="word", initial_source_xy=[1, 2],
               acceptable_y=[4, 4], initial_y=2, initial_error_px=2,
               final_error_px=2, cumulative_shift_px=0)
    trajectory = {"markers": [row], "termination": "collision",
                  "steps": [{"collision_ids": [["a", "b"]], "inversion_ids": [], "y": [4]}]}
    metric = batch._page_metrics(trajectory, trajectory)
    assert metric["first_error_sum_px"] == 2 and metric["first_in_range"] == 0


def test_marker_and_page_weighting_are_distinct():
    def report(page, errors):
        rows = [dict(pdic_index=i, id=str(i), word="word", initial_source_xy=[1, i],
                     acceptable_y=[0, 0], initial_y=i, initial_error_px=i,
                     final_error_px=e, cumulative_shift_px=0) for i, e in enumerate(errors)]
        return {"project": "book", "page": page, "configurations": [
            {"name": "baseline", "trajectory": {"markers": rows, "termination": "fixed_point",
                "steps": [{"collision_ids": [], "inversion_ids": [], "y": errors}]}}]}
    result = batch._aggregate([report("1", [4]), report("2", [0, 0, 0])], ["baseline"])[0]
    assert result["marker_weighted_final_error_px"] == 1
    assert result["page_equal_final_error_px"] == 2
