"""Frozen bytes and real parser/transform integration; synthetic image and PDIC."""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_existing_marker_study as study


def spec(path):
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


def fixture(tmp_path, transform="identity", encoding="utf-8"):
    # Build a canonical page then derive a source image and matching PDIC point.
    gray = np.full((170, 130), 255, dtype=np.uint8)
    gray[40:61, 15:85] = 0
    image = Image.fromarray(gray)
    if transform == "rotate_ccw90":
        image = image.transpose(Image.Transpose.ROTATE_270)
        source_xy = [137, 15]
    elif transform == "rotate_cw90":
        image = image.transpose(Image.Transpose.ROTATE_90)
        source_xy = [32, 114]
    elif transform == "mirror_x":
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        source_xy = [114, 32]
    else:
        source_xy = [15, 32]
    source = tmp_path/"page.png"
    image.save(source)
    pdic = tmp_path/"page.pdic"
    pdic.write_bytes(("啁𠯩#" + "#".join(map(str, source_xy)) + "\n").encode(encoding))
    reference = save(tmp_path/"review.json", {
        "format": "picture-capture-existing-marker-reference-v1",
        "project": "book", "page": "001", "reviewer": "manual", "split": "development",
        "label_source": "independent_manual_review", "complete_page_reviewed": True,
        "image_sha256": spec(source)["sha256"], "pdic_sha256": spec(pdic)["sha256"],
        "source_size": list(image.size), "transform": transform,
        "markers": [dict(pdic_index=0, source_xy=source_xy, word="啁𠯩",
                         id="a", lane="left", line_height=26, column_left=10,
                         column_right=110, lower_bound=0, upper_bound=170,
                         acceptable_y=[37, 38])],
    })
    settings = save(tmp_path/"effective.json", {
        "separator_y_max_shift_ratio": .45, "paddle_separator_search_ratio": .30,
        "paddle_separator_safety_px": 2, "paddle_separator_roi_width_ratio": 100.,
        "paddle_separator_column_margin": 0, "paddle_separator_band_radius": 2,
    })
    plan = save(tmp_path/"plan.json", {
        "format": "picture-capture-existing-marker-plan-v1", "revision": "fixture",
        "transform": transform, "max_steps": 5, "image": spec(source), "pdic": spec(pdic),
        "reference": spec(reference), "effective_settings": spec(settings),
        "configurations": [{"name": "baseline", "overrides": {}},
                           {"name": "gap4", "overrides": {"paddle_separator_safety_px": 4}}],
    })
    return plan


@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_real_pdic_binding_and_transform(tmp_path, transform, encoding):
    plan = fixture(tmp_path, transform, encoding)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    report = study.run(plan)
    baseline, variant = report["configurations"]
    a, b = baseline["trajectory"]["markers"][0], variant["trajectory"]["markers"][0]
    assert a["word"] == b["word"] == "啁𠯩"
    assert a["initial_y"] == 32 and a["final_y"] == 38 and b["final_y"] == 36
    assert a["final_error_px"] == 0 and b["final_error_px"] == 1
    mapping = study.LayoutTransform(transform)
    assert tuple(a["final_source_xy"]) == mapping.canonical_to_source_point(
        15, 38, tuple(report["source_size"]))
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize("fault", ["changed_pdic", "changed_image", "wrong_word", "wrong_xy",
                                    "wrong_index", "wrong_digest", "empty_review", "validation",
                                    "unknown_parameter", "same_value", "boolean_number"])
def test_frozen_study_rejects_invalid_inputs(tmp_path, fault):
    plan = fixture(tmp_path)
    doc = json.loads(plan.read_bytes())
    if fault in ("changed_pdic", "changed_image"):
        key = fault.split("_")[1]
        with (tmp_path/doc[key]["path"]).open("ab") as handle:
            handle.write(b"x")
    elif fault in ("unknown_parameter", "same_value", "boolean_number"):
        doc["configurations"][1]["overrides"] = {
            "unknown_parameter": {"columns": 2},
            "same_value": {"paddle_separator_safety_px": 2},
            "boolean_number": {"paddle_separator_safety_px": True},
        }[fault]
        save(plan, doc)
    else:
        ref = tmp_path/doc["reference"]["path"]
        review = json.loads(ref.read_bytes())
        if fault == "wrong_word":
            review["markers"][0]["word"] = "different"
        elif fault == "wrong_xy":
            review["markers"][0]["source_xy"][1] += 1
        elif fault == "wrong_index":
            review["markers"][0]["pdic_index"] = 1
        elif fault == "wrong_digest":
            review["pdic_sha256"] = "0"*64
        elif fault == "empty_review":
            review["markers"] = []
        elif fault == "validation":
            review["split"] = "validation"
        save(ref, review)
        doc["reference"] = spec(ref)
        save(plan, doc)
    with pytest.raises(ValueError):
        study.run(plan)
