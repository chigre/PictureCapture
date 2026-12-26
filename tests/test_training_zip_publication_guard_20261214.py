"""Training archive publication and output scope guards."""
from pathlib import Path
from zipfile import ZipFile

import pytest

from picture_capture.training.zip_publish import make_training_zip


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("nested", [False, True])
def test_training_zip_cannot_include_its_previous_output(tmp_path, existing, nested):
    stage = tmp_path / "stage"
    (stage / "nested").mkdir(parents=True)
    (stage / "annotation.json").write_bytes(b"{}")
    target = (stage / "nested" if nested else stage) / "dataset.zip"
    if existing:
        target.write_bytes(b"previous archive")
    with pytest.raises(ValueError, match="staging"):
        make_training_zip(stage, target)
    if existing:
        assert target.read_bytes() == b"previous archive"
    else:
        assert not target.exists()
    assert not list(stage.rglob(".*.tmp"))


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("fault", ["noop", "before", "after", "foreign"])
def test_training_zip_never_reports_unverified_publication_as_success(tmp_path, monkeypatch, existing, fault):
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "annotation.json").write_bytes(b"{}")
    target = tmp_path / "dataset.zip"
    if existing:
        target.write_bytes(b"previous archive")
    real_replace = Path.replace

    def replace(source, destination):
        if source.name.endswith(".tmp"):
            if fault == "noop":
                return destination
            if fault == "before":
                raise OSError("before replacement")
            real_replace(source, destination)
            if fault == "after":
                raise OSError("after replacement")
            if fault == "foreign":
                foreign = tmp_path / "foreign"
                foreign.write_bytes(b"foreign")
                real_replace(foreign, destination)
            return destination
        return real_replace(source, destination)

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises((OSError, RuntimeError)):
        make_training_zip(stage, target)
    if fault == "after":
        with ZipFile(target) as archive:
            assert archive.read("annotation.json") == b"{}"
    elif fault == "foreign":
        assert target.read_bytes() == b"foreign"
    elif existing:
        assert target.read_bytes() == b"previous archive"
    else:
        assert not target.exists()
    assert (stage / "annotation.json").read_bytes() == b"{}"
    assert not list(tmp_path.glob(".*.tmp"))
