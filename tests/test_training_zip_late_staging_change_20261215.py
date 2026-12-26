"""An earlier archived member must remain stable until publication."""
from pathlib import Path
from zipfile import ZipFile

import pytest

from picture_capture.training import zip_publish as owner


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("fault", ["rewrite", "replace", "unlink"])
def test_later_member_cannot_hide_earlier_source_change(tmp_path, monkeypatch, existing, fault):
    stage = tmp_path / "stage"
    stage.mkdir()
    first = stage / "a.bin"
    last = stage / "z.bin"
    first.write_bytes(b"original")
    last.write_bytes(b"later member")
    target = tmp_path / "dataset.zip"
    if existing:
        target.write_bytes(b"previous archive")
    real_write = ZipFile.write

    def write(self, filename, *args, **kwargs):
        result = real_write(self, filename, *args, **kwargs)
        if Path(filename) == last:
            if fault == "rewrite":
                first.write_bytes(b"changed, longer content")
            elif fault == "replace":
                other = tmp_path / "replacement"
                other.write_bytes(b"replacement bytes")
                other.replace(first)
            else:
                first.unlink()
        return result

    monkeypatch.setattr(ZipFile, "write", write)
    with pytest.raises(OSError):
        owner.make_training_zip(stage, target)
    if existing:
        assert target.read_bytes() == b"previous archive"
    else:
        assert not target.exists()
    assert not list(tmp_path.glob(".*.tmp"))


def test_source_change_during_manifest_validation_prevents_publication(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    stage.mkdir()
    source = stage / "annotation.json"
    source.write_bytes(b"{}")
    target = tmp_path / "dataset.zip"
    target.write_bytes(b"previous archive")
    validate = owner._validate_training_manifest

    def changed(archive, *, required):
        validate(archive, required=required)
        source.write_bytes(b'{"changed": true}')

    monkeypatch.setattr(owner, "_validate_training_manifest", changed)
    with pytest.raises(OSError, match="归档后"):
        owner.make_training_zip(stage, target)
    assert target.read_bytes() == b"previous archive"
    assert not list(tmp_path.glob(".*.tmp"))


def test_stable_archive_and_cancellation_keep_existing_contract(tmp_path):
    stage = tmp_path / "stage"
    stage.mkdir()
    files = {"a.bin": b"a" * 4000, "中 文.txt": "詞條".encode(), "nested/a.json": b"{}"}
    for name, data in files.items():
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    target = owner.make_training_zip(stage, tmp_path / "dataset.zip")
    with ZipFile(target) as archive:
        assert {name: archive.read(name) for name in archive.namelist()} == files
    original = target.read_bytes()
    with pytest.raises(owner.TrainingExportCancelled):
        owner.make_training_zip(stage, target, should_stop=lambda: True)
    assert target.read_bytes() == original
    assert not list(tmp_path.glob(".*.tmp"))
