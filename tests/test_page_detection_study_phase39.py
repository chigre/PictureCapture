"""Independent marker metrics: synthetic geometry, not actual scan accuracy."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("evaluate_page_detection_study", ROOT / "scripts/evaluate_page_detection_study.py")
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


def marker(id, x, y, word="a", lane=None):
    row = dict(id=id, source_xy=[x,y], word=word)
    if lane is not None:
        row["lane"] = lane
    return row


def fixture():
    shared = dict(project="book", page="001", split="validation", stratum="latin",
                  image_sha256="a"*64, source_size=[100,100])
    reference = dict(shared, format="picture-capture-page-reference-v1",
                     reviewer="reviewer", complete_page_reviewed=True, label_source="independent_manual_review",
                     transform="identity", lanes=[dict(id="A",source_box=[0,0,40,100]),
                                                  dict(id="B",source_box=[50,0,90,100])],
                     markers=[marker("a",10,20,lane="A"), marker("b",10,40,lane="A"),
                              marker("c",60,20,lane="B")])
    prediction = dict(shared, format="picture-capture-page-prediction-v1",
                      config="baseline", mode="left_edge", revision="revision",
                      settings_sha256="b"*64,page_index=0,timing_ms=20.,
                      markers=[marker("p1",10,21),marker("p2",10,22),marker("p3",60,20),
                               marker("p4",45,40),marker("p5",28,40)])
    return reference,prediction


def test_misses_duplicates_and_outside_lane_not_hidden_by_detector_geometry():
    r,p = fixture()
    result = study.evaluate_page(r,p,tolerance_v=3,tolerance_u=5)
    assert (result["tp"],result["fp"],result["fn"]) == (2,3,1)
    assert result["possible_duplicate_fp"] == 1
    assert result["outside_lane_fp"] == 1
    assert result["false_negatives"][0]["id"] == "b"
    assert result["offsets"]["v"]["median"] == .5
    assert result["matches"][0]["predicted_id"] == "p1"


def test_true_blank_page_and_no_predictions_are_not_missing_truth():
    r,p = fixture()
    r["markers"] = []
    p["markers"] = []
    result = study.evaluate_page(r,p,tolerance_v=3,tolerance_u=5)
    assert result["count_exact_page"] and result["recall"] is None and result["f1"] is None
    p["markers"] = [marker("p",10,20)]
    result = study.evaluate_page(r,p,tolerance_v=3,tolerance_u=5)
    assert result["fp"] == 1 and result["precision"] == 0


def test_rotated_reading_axis_uses_source_x_not_source_y():
    r,p = fixture()
    r["transform"] = "rotate_ccw90"
    r["lanes"] = [dict(id="A",source_box=[0,0,100,40])]
    r["markers"] = [marker("r",80,10,lane="A")]
    p["markers"] = [marker("p",78,11)]
    result = study.evaluate_page(r,p,tolerance_v=2,tolerance_u=1)
    assert result["tp"] == 1
    assert result["matches"][0]["delta_v"] == 2
    assert result["matches"][0]["delta_x"] == -2


@pytest.mark.parametrize("fault", ["incomplete", "overlap", "wrong_lane", "duplicate_truth", "image_mismatch", "outside"])
def test_invalid_reference_or_prediction_rejected(fault):
    r,p = fixture()
    if fault == "incomplete":
        r["complete_page_reviewed"] = False
    elif fault == "overlap":
        r["lanes"][1]["source_box"] = [30,0,90,100]
    elif fault == "wrong_lane":
        r["markers"][0]["lane"] = "B"
    elif fault == "duplicate_truth":
        r["markers"].append(marker("d",10,20,lane="A"))
    elif fault == "image_mismatch":
        p["image_sha256"] = "c"*64
    else:
        p["markers"][0]["source_xy"] = [100,0]
    with pytest.raises(ValueError):
        study.evaluate_page(r,p,tolerance_v=3,tolerance_u=5)


def write(path, value):
    path.write_text(json.dumps(value),encoding="utf-8")
    return path


def test_pooled_comparison_requires_balanced_pages_and_exact_reference(tmp_path):
    r,p = fixture()
    a = (write(tmp_path/"r.json",r),write(tmp_path/"p.json",p))
    q = deepcopy(p)
    q["config"] = "alternate"
    b = (a[0],write(tmp_path/"q.json",q))
    result = study.evaluate([a,b],tolerance_v=3,tolerance_u=5)
    assert len(result["summaries"]) == 4
    assert result["summaries"][0]["tp"] == 2
    r2,p2 = fixture()
    r2.update(page="002",image_sha256="d"*64)
    p2.update(page="002",image_sha256="d"*64)
    c = (write(tmp_path/"r2.json",r2),write(tmp_path/"p2.json",p2))
    with pytest.raises(ValueError,match="unbalanced"):
        study.evaluate([a,b,c],tolerance_v=3,tolerance_u=5)
    r["reviewer"] = "other"
    with pytest.raises(ValueError,match="exact reference"):
        study.evaluate([a,(write(tmp_path/"changed.json",r),b[1])],tolerance_v=3,tolerance_u=5)


def test_template_never_claims_complete_review(tmp_path):
    from PIL import Image
    from types import SimpleNamespace
    path = tmp_path/"page.png"
    with Image.new("RGB",(20,10)) as image:
        image.save(path)
    result = study.annotation_template(SimpleNamespace(image=path,project="b",page="1",
        split="development",stratum="latin",transform="identity"))
    assert result["source_size"] == [20,10] and not result["complete_page_reviewed"]
    with pytest.raises(ValueError):
        study.validate_reference(result)
