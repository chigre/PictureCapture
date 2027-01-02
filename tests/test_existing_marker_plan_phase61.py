"""Preflight bridges completed reviewer exports and the actual study runner."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import prepare_existing_marker_plan as builder
import run_existing_marker_study as study
from test_existing_marker_study_phase55 import fixture, save


def build(root, doc):
    return builder.build_plan(root/doc["image"]["path"], root/doc["pdic"]["path"],
        root/doc["reference"]["path"], root/doc["effective_settings"]["path"],
        doc["configurations"], revision=doc["revision"], max_steps=doc["max_steps"])


@pytest.mark.parametrize("split", ["development", "validation"])
def test_preflight_no_algorithm_execution_and_frozen_identity(tmp_path, monkeypatch, split):
    old = fixture(tmp_path, "rotate_ccw90", "utf-16")
    doc = json.loads(old.read_bytes())
    ref_path = tmp_path/doc["reference"]["path"]
    ref = json.loads(ref_path.read_bytes())
    ref["split"] = split
    save(ref_path, ref)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with monkeypatch.context() as m:
        def unexpected(*args, **kwargs):
            pytest.fail("preflight must not run refinement")
        m.setattr(study, "evaluate_trajectory", unexpected)
        plan = build(tmp_path, doc)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    path = save(tmp_path/"generated.json", plan)
    if split == "development":
        result = study.run(path)
    else:
        result = study.run_frozen(path.read_bytes(), tmp_path, split=split, selected="gap4")
    assert result["split"] == split
    assert result["configurations"][0]["trajectory"]["markers"][0]["final_y"] == 38
    assert result["configurations"][1]["trajectory"]["markers"][0]["final_y"] == 36
    assert result["input_sha256"] == {k: plan[k]["sha256"] for k in
                                     ("image", "pdic", "reference", "effective_settings")}


@pytest.mark.parametrize("fault", ["draft", "bad_geometry", "wrong_word", "changed_pdic"])
def test_preflight_rejects_invalid_completed_reference(tmp_path, fault):
    old = fixture(tmp_path)
    doc = json.loads(old.read_bytes())
    ref_path = tmp_path/doc["reference"]["path"]
    review = json.loads(ref_path.read_bytes())
    if fault == "draft":
        review["complete_page_reviewed"] = False
    elif fault == "bad_geometry":
        review["markers"][0]["line_height"] = None
    elif fault == "wrong_word":
        review["markers"][0]["word"] = "wrong"
    else:
        pdic = tmp_path/doc["pdic"]["path"]
        pdic.write_bytes(pdic.read_bytes()+b" ")
    save(ref_path, review)
    with pytest.raises(ValueError):
        build(tmp_path, doc)
