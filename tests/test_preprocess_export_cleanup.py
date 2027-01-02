"""Committed export housekeeping cannot block opening or later exports."""
from pathlib import Path

from PIL import Image
import pytest

from picture_capture.models import ProjectState
from picture_capture.persistence.file_publication import (
    _publish_temp_path, publish_file_transaction,
)
from picture_capture.preprocess.storage import (
    _journal_directory, _publication_lock, _recover_publications, processed_output_root,
)


@pytest.mark.parametrize("blocked", ["backup", "marker"])
def test_committed_preprocess_export_cleanup_is_retryable(tmp_path, monkeypatch, blocked):
    scan = tmp_path / "scan.png"
    with Image.new("RGB", (24, 24), "white") as image:
        image.save(scan)
    ProjectState.open(tmp_path)
    output = processed_output_root(tmp_path)
    image_target = output / scan.name
    report_target = output.parent / "meta" / "scan.preprocess.json"
    report_target.parent.mkdir()
    image_target.write_bytes(b"old processed image")
    report_target.write_bytes(b"old report")
    directory = _journal_directory(output.parent)
    unlink = Path.unlink

    def fail_cleanup(path, *args, **kwargs):
        if ((blocked == "backup" and path.suffix == ".bak")
                or (blocked == "marker" and path.name.endswith(".committed.json"))):
            raise PermissionError("synthetic cleanup-only denial")
        return unlink(path, *args, **kwargs)

    def publish(image, report):
        replacements = []
        for target, data in ((image_target, image), (report_target, report)):
            temp = _publish_temp_path(target)
            temp.write_bytes(data)
            replacements.append((temp, target))
        try:
            with _publication_lock(directory):
                _recover_publications(directory, output.parent)
                publish_file_transaction(
                    replacements, namespace="preprocess", rollback_failure="test publication failed",
                    journal_directory=directory, defer_committed_cleanup=True,
                )
        finally:
            for temp, _ in replacements:
                temp.unlink(missing_ok=True)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_cleanup)
        publish(b"new result", b"new report")
        assert list(directory.glob("*.committed.json"))
        assert ProjectState.open(tmp_path).images == [scan]
        publish(b"newest result", b"newest report")
        assert image_target.read_bytes() == b"newest result"
        assert report_target.read_bytes() == b"newest report"

    assert ProjectState.open(tmp_path).images == [scan]
    assert image_target.read_bytes() == b"newest result"
    assert report_target.read_bytes() == b"newest report"
    assert not list(directory.glob("*.committed.json"))
    assert not list(output.parent.rglob("*.bak"))


def test_corrupt_committed_preprocess_export_journal_still_blocks_recovery(tmp_path):
    scan = tmp_path / "scan.png"
    with Image.new("RGB", (24, 24), "white") as image:
        image.save(scan)
    ProjectState.open(tmp_path)
    output = processed_output_root(tmp_path)
    target = output / scan.name
    target.write_bytes(b"verified preceding output")
    directory = _journal_directory(output.parent)
    directory.mkdir()
    marker = directory / ".preprocess-publish-test.committed.json"
    marker.write_bytes(b"invalid journal")

    with pytest.raises(ValueError):
        ProjectState.open(tmp_path)
    assert target.read_bytes() == b"verified preceding output"
    assert marker.read_bytes() == b"invalid journal"
