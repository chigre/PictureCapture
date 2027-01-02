"""Synthetic split design and manually frozen selection."""
import json
from pathlib import Path
import sys

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_existing_marker_split as study
from test_existing_marker_batch_phase56 import make_batch
from test_existing_marker_study_phase55 import save, spec


def setup(tmp_path, *, project_overlap=False, image_overlap=False):
    for split in ("development", "validation"):
        root = tmp_path/split
        root.mkdir()
        manifest = make_batch(root)
        doc = json.loads(manifest.read_bytes())
        doc["configurations"].append({"name": "gap6", "overrides": {"paddle_separator_safety_px": 6}})
        for n, page in enumerate(doc["pages"]):
            child_path = root/page["plan"]["path"]
            child = json.loads(child_path.read_bytes())
            ref_path = child_path.parent/child["reference"]["path"]
            ref = json.loads(ref_path.read_bytes())
            ref["split"] = split
            if split == "validation":
                if not project_overlap:
                    page["project"] = ref["project"] = "val" + str(n)
                if not image_overlap:
                    image_path = child_path.parent/child["image"]["path"]
                    with Image.open(image_path) as im:
                        image = im.copy()
                    image.putpixel((0, 0), 254)
                    image.save(image_path)
                    child["image"] = spec(image_path)
                    ref["image_sha256"] = child["image"]["sha256"]
            save(ref_path, ref)
            child["reference"] = spec(ref_path)
            child["configurations"] = doc["configurations"]
            save(child_path, child)
            page["plan"]["sha256"] = spec(child_path)["sha256"]
        save(manifest, doc)
    return save(tmp_path/"design.json", {
        "format": "picture-capture-existing-marker-design-v1",
        **{split: {**spec(tmp_path/split/"batch.json"), "path": split+"/batch.json"}
           for split in ("development", "validation")}})


def test_only_frozen_variant_evaluated_in_validation(tmp_path):
    design = setup(tmp_path)
    dev = study.development(design)
    assert dev["complete"] and len(dev["evaluation"]) == 3
    report = save(tmp_path/"dev.json", dev)
    choice = save(tmp_path/"freeze.json", study.freeze(design, report, "gap4", "reviewer"))
    val = study.validation(design, report, choice)
    assert val["complete"] and val["split"] == "validation"
    assert [r["name"] for r in val["evaluation"]] == ["baseline", "gap4"]
    assert all(len(a["report"]["configurations"]) == 2 for a in val["attempts"])


@pytest.mark.parametrize("kind", ["project", "image"])
def test_cross_split_leakage_rejected(tmp_path, kind):
    design = setup(tmp_path, project_overlap=kind == "project", image_overlap=kind == "image")
    with pytest.raises(ValueError, match=kind + " leakage"):
        study.development(design)


@pytest.mark.parametrize("fault", ["partial", "aggregate", "input", "changed_report", "changed_design"])
def test_freeze_integrity(tmp_path, fault):
    design = setup(tmp_path)
    dev = study.development(design)
    report = save(tmp_path/"dev.json", dev)
    choice = save(tmp_path/"freeze.json", study.freeze(design, report, "gap4", "reviewer"))
    if fault == "partial":
        dev["attempts"].pop()
    elif fault == "aggregate":
        dev["evaluation"][0]["markers"] += 1
    elif fault == "input":
        dev["attempts"][0]["report"]["input_sha256"]["image"] = "0"*64
    if fault in ("partial", "aggregate", "input"):
        save(report, dev)
        with pytest.raises(ValueError):
            study.freeze(design, report, "gap4", "reviewer")
    else:
        target = report if fault == "changed_report" else design
        target.write_bytes(target.read_bytes() + b" ")
        with pytest.raises(ValueError):
            study.validation(design, report, choice)


@pytest.mark.parametrize("selected", ["baseline", "unknown"])
def test_invalid_selection(tmp_path, selected):
    design = setup(tmp_path)
    report = save(tmp_path/"dev.json", study.development(design))
    with pytest.raises(ValueError, match="explicit nonbaseline"):
        study.freeze(design, report, selected, "reviewer")
