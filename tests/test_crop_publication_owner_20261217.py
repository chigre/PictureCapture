"""Project opening and publication cannot consume another writer's live journal."""

import json
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image
import pytest

from picture_capture.models import ProjectState
from picture_capture.persistence.project_storage import qt_root


WRITER = """
import os
from pathlib import Path
import sys
import time

from picture_capture.processing_core import PageCropPlan, write_page_crop_plan

root, mode = Path(sys.argv[1]), sys.argv[2]
name = sys.argv[3] if len(sys.argv) > 3 else "page"
from picture_capture.persistence.project_storage import qt_root
target = qt_root(root) / "CropPlan" / f"{name}.json"
replace = os.replace

if mode == "wait":
    def stop_after_original_moves(src, dst):
        replace(src, dst)
        if Path(src) == target:
            (root / "original-moved").touch()
            deadline = time.monotonic() + 20
            while not (root / "release-writer").is_file():
                if time.monotonic() >= deadline:
                    raise TimeoutError("writer fixture was not released")
                time.sleep(0.01)
    os.replace = stop_after_original_moves
elif mode == "crash":
    def exit_after_original_moves(src, dst):
        replace(src, dst)
        if Path(src) == target:
            os._exit(79)
    os.replace = exit_after_original_moves

write_page_crop_plan(root, name, PageCropPlan([], []))
"""

OPENER = """
from pathlib import Path
import sys
from picture_capture.crop import publish
from picture_capture.models import ProjectState

root = Path(sys.argv[1])
if hasattr(publish, "_publication_lock"):
    lock = publish._publication_lock
    def signal_lock(directory):
        (root / "recovery-lock-attempt").touch()
        return lock(directory)
    publish._publication_lock = signal_lock
ProjectState.open(root)
"""


def _fixture(root: Path) -> Path:
    Image.new("RGB", (24, 24), "white").save(root / "page.png")
    ProjectState.open(root)
    target = qt_root(root) / "CropPlan" / "page.json"
    target.parent.mkdir(parents=True)
    target.write_bytes(b'{"old": true}')
    return target


def _wait_until(predicate, *children):
    deadline = time.monotonic() + 10
    while not predicate():
        if any(child.poll() is not None for child in children):
            pytest.fail("subprocess exited before reaching the synchronization point")
        if time.monotonic() >= deadline:
            pytest.fail("subprocess did not reach the synchronization point")
        time.sleep(0.01)


def _assert_committed(target):
    assert json.loads(target.read_text(encoding="utf-8")) != {"old": True}
    assert not list(target.parent.glob(".*.bak"))
    assert not list(target.parent.parent.glob("*/.crop-publish-*.json"))


def test_reopen_waits_for_live_crop_plan_publisher(tmp_path):
    target = _fixture(tmp_path)
    with subprocess.Popen([sys.executable, "-c", WRITER, str(tmp_path), "wait"]) as writer:
        try:
            _wait_until((tmp_path / "original-moved").is_file, writer)
            assert not target.exists()
            with subprocess.Popen([sys.executable, "-c", OPENER, str(tmp_path)]) as opener:
                try:
                    _wait_until((tmp_path / "recovery-lock-attempt").is_file, writer, opener)
                    assert opener.poll() is None
                    assert not target.exists()
                finally:
                    (tmp_path / "release-writer").touch()
                assert writer.wait(timeout=15) == 0
                assert opener.wait(timeout=15) == 0
        finally:
            (tmp_path / "release-writer").touch()
    _assert_committed(target)


@pytest.mark.parametrize("recover_with", ["reopen", "another_writer"])
def test_abandoned_crop_publication_releases_lock_and_recovers(tmp_path, recover_with):
    target = _fixture(tmp_path)
    result = subprocess.run([sys.executable, "-c", WRITER, str(tmp_path), "crash"], timeout=15)
    assert result.returncode == 79
    assert not target.exists()
    assert len(list(target.parent.parent.glob("*/.crop-publish-*.pending.json"))) == 1
    if recover_with == "reopen":
        assert ProjectState.open(tmp_path).images == [tmp_path / "page.png"]
        assert target.read_bytes() == b'{"old": true}'
    else:
        result = subprocess.run([sys.executable, "-c", WRITER, str(tmp_path), "normal"], timeout=15)
        assert result.returncode == 0
        _assert_committed(target)
    assert not list(target.parent.glob(".*.bak"))
    assert not list(target.parent.parent.glob("*/.crop-publish-*.json"))


def test_reexport_recovers_before_matching_stale_crops(tmp_path):
    from picture_capture import processing_core as core
    from picture_capture.crop.publish import _journal_path, _page_lane, _write_journal
    from picture_capture.models import AppSettings

    _fixture(tmp_path)
    qt = qt_root(tmp_path)
    output = qt / "PSW"
    stale = output / "page_SW_099.png"
    backup = output / ".page_SW_099.png.old.bak"
    foreign = output / "other_SW_099.png"
    backup.write_bytes(b"original abandoned crop")
    foreign.write_bytes(b"other page")
    journal = _journal_path(_page_lane(qt, "page"), "abandoned")
    _write_journal(journal, {
        "version": 1,
        "originals": [{"target": str(stale), "backup": str(backup), "existed": True}],
        "staged": [],
    })

    # No rows, no manifest: this real postproduction path still has a deletion
    # to publish, even though the old image isn't visible before recovery.
    assert core.split_single_lines(
        tmp_path / "page.png", [], AppSettings(), output, page_sections=[],
        write_manifest=False,
    ) == []
    assert not stale.exists() and not backup.exists() and not journal.exists()
    assert foreign.read_bytes() == b"other page"


def test_deletion_only_crop_rolls_back_if_a_later_move_fails(tmp_path, monkeypatch):
    import os

    from picture_capture import processing_core as core
    from picture_capture.models import AppSettings

    _fixture(tmp_path)
    output = qt_root(tmp_path) / "PSW"
    first = output / "page_SW_010.png"
    second = output / "page_SW_011.png"
    first.write_bytes(b"original crop one")
    second.write_bytes(b"original crop two")
    replace = os.replace
    moves = []

    def fail(src, dst):
        if Path(dst).suffix == ".bak":
            moves.append(Path(src))
            if len(moves) == 2:
                raise PermissionError("synthetic file move failure")
        return replace(src, dst)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(PermissionError, match="synthetic file move failure"):
        core.split_single_lines(
            tmp_path / "page.png", [], AppSettings(), output, page_sections=[],
            write_manifest=False,
        )
    assert set(moves) == {first, second}
    assert first.read_bytes() == b"original crop one"
    assert second.read_bytes() == b"original crop two"
    assert not list(output.glob(".*.bak"))
    assert not list(output.parent.glob("*/.crop-publish-*.json"))


def test_independent_crop_lane_can_publish_while_first_page_is_busy(tmp_path):
    from picture_capture.crop.publish import _page_lane

    target = _fixture(tmp_path)
    qt = qt_root(tmp_path)
    assert _page_lane(qt, "page") != _page_lane(qt, "other")
    assert _page_lane(qt, "page") == _page_lane(qt, "PAGE")
    assert _page_lane(qt, "pág") == _page_lane(qt, "pa\u0301g")
    with subprocess.Popen([sys.executable, "-c", WRITER, str(tmp_path), "wait"]) as writer:
        try:
            _wait_until((tmp_path / "original-moved").is_file, writer)
            unrelated = subprocess.run(
                [sys.executable, "-c", WRITER, str(tmp_path), "normal", "other"],
                timeout=8,
            )
            assert unrelated.returncode == 0
            assert (target.parent / "other.json").is_file()
            assert not target.exists()
        finally:
            (tmp_path / "release-writer").touch()
        assert writer.wait(timeout=15) == 0
    _assert_committed(target)


@pytest.mark.parametrize("suffix", [".png", ".tif"])
@pytest.mark.parametrize("recover_with", ["reopen", "another_writer", "restore_missing_scan"])
def test_publication_restores_dot_prefixed_project_crop(tmp_path, suffix, recover_with):
    from picture_capture.crop.publish import _publish_file_transaction, _publish_temp_path

    scan = tmp_path / (".scan_SW_1" + suffix)
    with Image.new("RGB", (24, 24), "white") as image:
        image.save(scan)
    assert ProjectState.open(tmp_path).images == [scan]
    target = qt_root(tmp_path) / "PSW" / f"{scan.stem}_SW_PAGE.png"
    target.write_bytes(b"previous output")
    child = subprocess.run([sys.executable, "-c", """
import os
from pathlib import Path
import sys
from picture_capture.crop.publish import _publish_file_transaction, _publish_temp_path

page, target = map(Path, sys.argv[1:])
replace = os.replace
def terminate(source, destination):
    replace(source, destination)
    if Path(destination) == target and Path(source).suffix == ".tmp":
        os._exit(79)
os.replace = terminate
temp = _publish_temp_path(target)
temp.write_bytes(b"interrupted output")
_publish_file_transaction([(temp, target)], project_root=page.parent, page_stem=page.stem)
""", str(scan), str(target)], timeout=20)
    assert child.returncode == 79
    assert target.read_bytes() == b"interrupted output"
    if recover_with == "restore_missing_scan":
        moved = scan.with_suffix(".not-an-image")
        scan.rename(moved)
        with pytest.raises(ValueError, match="Not a crop publication target"):
            ProjectState.open(tmp_path)
        assert target.read_bytes() == b"interrupted output"
        assert list(target.parent.parent.glob("*/.crop-publish-*.pending.json"))
        moved.rename(scan)
    if recover_with in ("reopen", "restore_missing_scan"):
        assert ProjectState.open(tmp_path).images == [scan]
        assert target.read_bytes() == b"previous output"
    else:
        temp = _publish_temp_path(target)
        temp.write_bytes(b"next output")
        with pytest.raises(OSError, match="stop this output publication"):
            def stop_after_recovery():
                assert target.read_bytes() == b"previous output"
                raise OSError("stop this output publication")
            try:
                _publish_file_transaction(
                    [(temp, target)], project_root=tmp_path, page_stem=scan.stem,
                    stale_paths=stop_after_recovery,
                )
            finally:
                temp.unlink(missing_ok=True)
        assert target.read_bytes() == b"previous output"
    assert not list(target.parent.glob(".*.bak"))
    assert not list(target.parent.parent.glob("*/.crop-publish-*.json"))


@pytest.mark.parametrize("folder,name,owner", [
    ("PSW", ".a_SW_name_SW_010.png", ".a_SW_name"),
    ("PSW", ".a.PSWords", ".a"),
    ("PWW", ".a_WW_000(0-1).png", ".a"),
    ("PWW", ".a.PWWWidths.json", ".a"),
    ("PIC", ".a_WW_001(P1).png", ".a"),
    ("PIC", ".a_PIC_001.png", ".a"),
    ("PIC", ".a.PPPictures", ".a"),
    ("PSW_UNLINED", ".a_UL_PAGE.png", ".a"),
    ("PSW_UNLINED", ".a.UnlinedLines", ".a"),
    ("CropPlan", ".a.json", ".a"),
    ("CropPlan", ".crop-publish-reserved.pending.json", None),
    ("PSW", ".a_SW_PAGE.png.tmp", None),
    ("PSW", ".a_SW_report.png", None),
    ("PWW", ".a_SW_002.png", None),
    ("PaddleOCR", ".a.json", None),
])
def test_dot_prefixed_crop_ownership_matches_canonical_names_only(tmp_path, folder, name, owner):
    from picture_capture.crop.output_ownership import hidden_crop_target_stem

    qt = tmp_path / "QT"
    assert hidden_crop_target_stem(qt / folder / name, qt) == owner
