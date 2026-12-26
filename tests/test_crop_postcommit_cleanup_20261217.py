"""An already-published crop must not be reported as an unsuccessful save."""
import os
from pathlib import Path

from PIL import Image
import pytest

from picture_capture.crop.publish import _publish_file_transaction, _publish_temp_path
from picture_capture.models import ProjectState
from picture_capture.persistence.project_storage import qt_root


def _fixture(root):
    scan = root / "page.png"
    with Image.new("RGB", (20, 20), "white") as image:
        image.save(scan)
    ProjectState.open(root)
    qt = qt_root(root)
    folder = qt / "PSW"
    target = folder / "page_SW_001.png"
    target.write_bytes(b"old output")
    return scan, qt, target


def _publish(root, target, new):
    temp = _publish_temp_path(target)
    temp.write_bytes(new)
    _publish_file_transaction([(temp, target)], project_root=root, page_stem="page")


@pytest.mark.parametrize("blocked", ["backup", "marker"])
def test_committed_crop_cleanup_can_retry_without_failing_open_or_publish(tmp_path, monkeypatch, blocked):
    scan, qt, target = _fixture(tmp_path)
    unlink = Path.unlink

    def fail_cleanup(path, *args, **kwargs):
        if ((blocked == "backup" and path.suffix == ".bak")
                or (blocked == "marker" and path.name.endswith(".committed.json"))):
            raise PermissionError("synthetic housekeeping-only denial")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_cleanup)
        _publish(tmp_path, target, b"new output")
        assert target.read_bytes() == b"new output"
        assert len(list(qt.glob("*/.crop-publish-*.committed.json"))) == 1
        assert ProjectState.open(tmp_path).images == [scan]
        _publish(tmp_path, target, b"newest output")
        assert target.read_bytes() == b"newest output"
        assert len(list(qt.glob("*/.crop-publish-*.committed.json"))) == 2

    assert ProjectState.open(tmp_path).images == [scan]
    assert target.read_bytes() == b"newest output"
    assert not list(qt.glob("*/.crop-publish-*.json"))
    assert not list(target.parent.glob(".*.bak"))


def test_pending_rollback_failure_is_not_hidden_as_cleanup(tmp_path, monkeypatch):
    _, qt, target = _fixture(tmp_path)
    replace = os.replace

    def fail_source_and_restore(src, dst):
        if Path(dst) == target and Path(src).suffix in {".tmp", ".bak"}:
            raise PermissionError("synthetic output and rollback denial")
        return replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_source_and_restore)
        with pytest.raises(RuntimeError, match="切图发布失败"):
            _publish(tmp_path, target, b"new output")
        assert not target.exists()
        assert len(list(qt.glob("*/.crop-publish-*.pending.json"))) == 1
        with pytest.raises(PermissionError, match="rollback denial"):
            ProjectState.open(tmp_path)

    ProjectState.open(tmp_path)
    assert target.read_bytes() == b"old output"
    assert not list(qt.glob("*/.crop-publish-*.json"))


def test_committed_marker_validation_failure_is_not_housekeeping(tmp_path):
    from picture_capture.crop.publish import _page_lane
    from picture_capture.persistence.file_publication import journal_path

    _, qt, target = _fixture(tmp_path)
    lane = _page_lane(qt, "page")
    lane.mkdir()
    marker = journal_path(lane, "test", "committed", namespace="crop")
    marker.write_bytes(b"not a validated journal")
    old = target.read_bytes()

    with pytest.raises(ValueError):
        ProjectState.open(tmp_path)

    assert target.read_bytes() == old
    assert marker.read_bytes() == b"not a validated journal"
