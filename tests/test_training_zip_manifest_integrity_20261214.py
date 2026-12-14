"""Validate actual training ZIP manifest members before publication."""
import copy
import json
from zipfile import ZipFile

import pytest

from picture_capture.training.zip_publish import make_training_zip


def _stage(root, version="v3"):
    stage = root / "stage"
    stage.mkdir()
    names = ["images/a.png", "annotations/a.json", "diagnostics/a.json",
             "project_context/profile.json"]
    for name in names:
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    row = {"page": "a.png", "image": names[0], "annotation": names[1],
           "ground_truth_count": 2}
    if version == "v3":
        row["unified_layout_diagnostic_json"] = names[2]
    manifest = {"format": "picture-capture-training-" + version,
                "page_count": 1, "ground_truth_line_count": 2,
                "page_records": [row], "project_context_files": [names[3]]}
    _write_manifest(stage, manifest)
    return stage, manifest


def _write_manifest(stage, manifest):
    (stage / "dataset_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


@pytest.mark.parametrize("version", ["v2", "v3", "generic", "no_manifest"])
def test_valid_training_and_generic_archives_keep_original_members(tmp_path, version):
    stage, manifest = _stage(tmp_path, version)
    if version == "generic":
        _write_manifest(stage, {})
    elif version == "no_manifest":
        (stage / "dataset_manifest.json").unlink()
    expected = {p.relative_to(stage).as_posix(): p.read_bytes()
                for p in stage.rglob("*") if p.is_file()}
    target = make_training_zip(stage, tmp_path / "dataset.zip")
    with ZipFile(target) as archive:
        assert {name: archive.read(name) for name in archive.namelist()} == expected


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("fault", [
    "image", "annotation", "diagnostic", "context", "count", "truth_count",
    "duplicate_page", "duplicate_ref", "bad_json", "invalid_records",
    "negative_truth", "directory_ref", "manifest_removed",
])
def test_invalid_manifest_cannot_replace_last_good_training_zip(tmp_path, existing, fault):
    stage, manifest = _stage(tmp_path)
    target = tmp_path / "dataset.zip"
    if existing:
        target.write_bytes(b"previous archive")
    row = manifest["page_records"][0]
    if fault in {"image", "annotation", "diagnostic", "context"}:
        name = {"image": row["image"], "annotation": row["annotation"],
                "diagnostic": row["unified_layout_diagnostic_json"],
                "context": manifest["project_context_files"][0]}[fault]
        (stage / name).unlink()
    elif fault == "count":
        manifest["page_count"] = 2
    elif fault == "truth_count":
        manifest["ground_truth_line_count"] = 3
    elif fault == "duplicate_page":
        manifest["page_records"].append(copy.deepcopy(row))
        manifest.update(page_count=2, ground_truth_line_count=4)
    elif fault == "duplicate_ref":
        manifest["page_records"].append(dict(row, page="b.png"))
        manifest.update(page_count=2, ground_truth_line_count=4)
    elif fault == "invalid_records":
        manifest["page_records"] = "bad"
    elif fault == "negative_truth":
        row["ground_truth_count"] = -1
        manifest["ground_truth_line_count"] = -1
    elif fault == "directory_ref":
        row["image"] = "images/"
    _write_manifest(stage, manifest)
    if fault == "bad_json":
        (stage / "dataset_manifest.json").write_text("not JSON", encoding="utf-8")

    def stop():
        if fault == "manifest_removed":
            (stage / "dataset_manifest.json").unlink(missing_ok=True)
        return False

    with pytest.raises(ValueError):
        make_training_zip(stage, target, should_stop=stop)
    if existing:
        assert target.read_bytes() == b"previous archive"
    else:
        assert not target.exists()
    assert not list(tmp_path.glob(".*.tmp"))


def test_missing_staging_does_not_publish_empty_training_zip(tmp_path):
    target = tmp_path / "dataset.zip"
    target.write_bytes(b"previous archive")
    with pytest.raises(ValueError, match="staging"):
        make_training_zip(tmp_path / "missing", target)
    assert target.read_bytes() == b"previous archive"
    assert not list(tmp_path.glob(".*.tmp"))
