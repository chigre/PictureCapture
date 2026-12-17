import json
import os
from pathlib import Path

from PIL import Image
import pytest

from picture_capture.preprocess.export_proof import (
    content_digest, record_export_proof, require_source_digest, verify_export_proof,
)
from picture_capture.preprocess.storage import processed_output_root, promote_processed_pages


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("change", ["none", "source", "output", "legacy", "wrong_page", "malformed"])
def test_export_proof(tmp_path, nested, change):
    page = tmp_path / "001.bmp"
    output = tmp_path / "processed.bmp"
    meta = tmp_path / "meta"
    report = (meta / "by-source" / f"{page.name}.preprocess.json" if nested
              else meta / f"{page.stem}.preprocess.json")
    report.parent.mkdir(parents=True)
    Image.new("RGB", (40, 50), "red").save(page)
    Image.new("RGB", (32, 42), "blue").save(output)
    report.write_text(json.dumps({"page": page.name, "export": {"output_filename": page.name}}))
    expected = content_digest(page)
    if change != "legacy":
        record_export_proof(report, page, output, expected)
    if change in {"source", "output"}:
        target = page if change == "source" else output
        stat = target.stat()
        with Image.open(target) as original:
            size = original.size
        Image.new("RGB", size, "green").save(target)
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert (target.stat().st_size, target.stat().st_mtime_ns) == (stat.st_size, stat.st_mtime_ns)
    elif change == "wrong_page":
        payload = json.loads(report.read_text())
        payload["page"] = "001.png"
        report.write_text(json.dumps(payload))
    elif change == "malformed":
        report.write_text("{")
    if change == "none":
        assert verify_export_proof(meta, page, output) == expected
        require_source_digest(page, expected)
    else:
        with pytest.raises(RuntimeError, match="重新执行"):
            verify_export_proof(meta, page, output)
        if change == "source":
            with pytest.raises(OSError):
                require_source_digest(page, expected)


def _page_pair(root, name):
    page = root / name
    Image.new("RGB", (40, 50), "red").save(page)
    output = processed_output_root(root)
    image = output / name
    Image.new("RGB", (32, 42), "blue").save(image)
    report = output.parent / "meta" / f"{page.stem}.preprocess.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"page": name, "export": {"output_filename": name}}), encoding="utf-8")
    record_export_proof(report, page, image, content_digest(page))
    return page, image, report


@pytest.mark.parametrize("failure", ["stale_source", "legacy", "publish"])
def test_failed_batch_preserves_all_originals_and_existing_backup(tmp_path, monkeypatch, failure):
    first, _, _ = _page_pair(tmp_path, "001.bmp")
    second, _, report = _page_pair(tmp_path, "002.bmp")
    backup = tmp_path / "__before__"
    backup.mkdir()
    existing = backup / "old.bmp"
    existing.write_bytes(b"existing first-generation backup")
    if failure == "stale_source":
        stamp = second.stat()
        Image.new("RGB", (40, 50), "green").save(second)
        os.utime(second, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    elif failure == "legacy":
        report.write_text(json.dumps({"page": second.name, "export": {"output_filename": second.name}}))
    else:
        real_replace = Path.replace

        def fail_second(source, target):
            if source.parent.name == ".__preprocess_working__.staging" and source.name == second.name:
                raise PermissionError("injected publish failure")
            return real_replace(source, target)

        monkeypatch.setattr(Path, "replace", fail_second)
    before = first.read_bytes(), second.read_bytes(), existing.read_bytes()
    with pytest.raises((RuntimeError, PermissionError)):
        promote_processed_pages(tmp_path, [first, second])
    assert (first.read_bytes(), second.read_bytes(), existing.read_bytes()) == before
    assert list(backup.iterdir()) == [existing]
    assert not (tmp_path / ".__preprocess_before__.staging").exists()
    assert not (tmp_path / ".__preprocess_working__.staging").exists()


@pytest.mark.parametrize("phase", ["publish", "finalize"])
def test_failed_rollback_retains_original_and_blocks_reopen(tmp_path, monkeypatch, phase):
    from picture_capture.models import ProjectState

    first, _, _ = _page_pair(tmp_path, "001.bmp")
    second, _, _ = _page_pair(tmp_path, "002.bmp")
    backup = tmp_path / "__before__"
    backup.mkdir()
    existing = backup / "old.bmp"
    existing.write_bytes(b"existing original")
    before = first.read_bytes(), second.read_bytes(), existing.read_bytes()
    real_replace = Path.replace
    stage = tmp_path / ".__preprocess_before__.staging"
    working = tmp_path / ".__preprocess_working__.staging"
    stored = (stage if phase == "publish" else backup) / first.name

    def fail(source, target):
        target = Path(target)
        if source.name == second.name and (
            (phase == "publish" and source.parent == working)
            or (phase == "finalize" and source.parent == stage and target.parent == backup)
        ):
            raise PermissionError("injected forward failure")
        if source == stored and target == first:
            raise PermissionError("injected restore failure")
        return real_replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail)
        with pytest.raises(RuntimeError, match="原图恢复未完成") as error:
            promote_processed_pages(tmp_path, [first, second])
    assert str(stored) in str(error.value)
    assert stored.read_bytes() == before[0]
    assert second.read_bytes() == before[1]
    assert existing.read_bytes() == before[2]
    assert stage.is_dir()
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail)
        with pytest.raises(RuntimeError, match="未完成的预处理切换"):
            ProjectState.open(tmp_path)
        with pytest.raises(RuntimeError):
            promote_processed_pages(tmp_path, [second])
    reopened = ProjectState.open(tmp_path)
    assert set(reopened.images) == {first, second}
    assert (first.read_bytes(), second.read_bytes(), existing.read_bytes()) == before
    assert not stage.exists() and not working.exists()


@pytest.mark.parametrize("point", ["preparing", "partial_copy", "pending", "move", "publish", "archive", "committed"])
def test_process_exit_promotion_recovers_before_page_discovery(tmp_path, point):
    import subprocess
    import sys
    from picture_capture.models import ProjectState

    # Establish managed storage before creating paired exports.
    for name in ("001.bmp", "002.bmp"):
        Image.new("RGB", (40, 50), "red").save(tmp_path / name)
    ProjectState.open(tmp_path)
    first, first_export, _ = _page_pair(tmp_path, "001.bmp")
    second, second_export, _ = _page_pair(tmp_path, "002.bmp")
    backup = tmp_path / "__before__"
    backup.mkdir()
    existing = backup / "old.bmp"
    existing.write_bytes(b"existing original")
    before = first.read_bytes(), second.read_bytes()
    after = first_export.read_bytes(), second_export.read_bytes()
    child = subprocess.run([sys.executable, "-c", """
import os
import shutil
import sys
from pathlib import Path
from picture_capture.models import ProjectState
from picture_capture.preprocess.storage import promote_processed_pages

root, point = Path(sys.argv[1]), sys.argv[2]
project = ProjectState.open(root)
real_replace = Path.replace

def interrupt(source, target):
    result = real_replace(source, target)
    target = Path(target)
    if (
        (point == "move" and target.parent.name == ".__preprocess_before__.staging" and target.name == "002.bmp")
        or (point == "publish" and source.parent.name == ".__preprocess_working__.staging")
        or (point == "archive" and target.parent.name == "__before__")
        or (point in {"preparing", "pending", "committed"}
            and target.name == ".__preprocess_promotion__.json"
            and f'"state": "{point}"' in target.read_text(encoding="utf-8"))
    ):
        os._exit(79)
    return result

def interrupt_copy(source, target):
    assert target.name == "001.bmp"
    target.write_bytes(Path(source).read_bytes()[:64])
    os._exit(79)

Path.replace = interrupt
if point == "partial_copy":
    shutil.copy2 = interrupt_copy
promote_processed_pages(root, project.images)
""", str(tmp_path), point], capture_output=True, text=True, timeout=60)
    assert child.returncode == 79, child.stderr
    if point == "partial_copy":
        staged = tmp_path / ".__preprocess_working__.staging" / first.name
        assert staged.read_bytes() == after[0][:64]
        assert (first.read_bytes(), second.read_bytes()) == before
    else:
        assert (tmp_path / ".__preprocess_promotion__.json").is_file()
    for _ in range(2):
        reopened = ProjectState.open(tmp_path)
        assert set(reopened.images) == {first, second}
        assert (first.read_bytes(), second.read_bytes()) == (after if point == "committed" else before)
        assert existing.read_bytes() == b"existing original"
        assert not (tmp_path / ".__preprocess_promotion__.json").exists()
        assert not (tmp_path / ".__preprocess_before__.staging").exists()
        assert not (tmp_path / ".__preprocess_working__.staging").exists()
        if point == "committed":
            assert ((backup / first.name).read_bytes(), (backup / second.name).read_bytes()) == before
        else:
            assert list(backup.iterdir()) == [existing]
    if point == "partial_copy":
        retried_backup, _ = promote_processed_pages(tmp_path, reopened.images)
        assert retried_backup == backup
        assert (first.read_bytes(), second.read_bytes()) == after
        assert ((backup / first.name).read_bytes(), (backup / second.name).read_bytes()) == before


@pytest.mark.parametrize("unexpected", ["unowned", "unknown_entry", "moved_original", "missing_original"])
def test_preparation_recovery_preserves_ambiguous_files(tmp_path, unexpected):
    from picture_capture.models import ProjectState
    from picture_capture.preprocess.promotion_recovery import (
        JOURNAL, ORIGINAL_STAGE, WORKING_STAGE, write_promotion_journal,
    )

    first, _, _ = _page_pair(tmp_path, "001.bmp")
    original = first.read_bytes()
    working = tmp_path / WORKING_STAGE
    working.mkdir()
    partial = working / first.name
    partial.write_bytes(b"partial copy")
    foreign = working / "notes.txt"
    source = first
    if unexpected != "unowned":
        write_promotion_journal(tmp_path, {
            "version": 1, "state": "preparing", "backup": "__before__",
            "backup_preexisted": False, "pages": [{"name": first.name}],
        })
    if unexpected == "unknown_entry":
        foreign.write_bytes(b"keep notes")
    elif unexpected == "moved_original":
        originals = tmp_path / ORIGINAL_STAGE
        originals.mkdir()
        source = first.replace(originals / first.name)
    elif unexpected == "missing_original":
        source = first.replace(tmp_path / "kept-original")

    with pytest.raises(RuntimeError, match="未完成的预处理切换"):
        ProjectState.open(tmp_path)

    assert source.read_bytes() == original
    assert partial.read_bytes() == b"partial copy"
    assert (tmp_path / JOURNAL).exists() == (unexpected != "unowned")
    if unexpected == "unknown_entry":
        assert foreign.read_bytes() == b"keep notes"


@pytest.mark.parametrize("blocked_path", [
    ".__preprocess_promotion__.json", ".__preprocess_before__.staging",
    ".__preprocess_working__.staging",
])
def test_committed_promotion_cleanup_does_not_misreport_save_or_block_open(tmp_path, monkeypatch, blocked_path):
    from picture_capture.models import ProjectState
    from picture_capture.preprocess.promotion_recovery import JOURNAL

    with Image.new("RGB", (40, 50), "red") as image:
        image.save(tmp_path / "001.bmp")
    ProjectState.open(tmp_path)  # establish managed output paths before exporting
    first, output, _ = _page_pair(tmp_path, "001.bmp")
    second, second_output, _ = _page_pair(tmp_path, "002.bmp")
    first_source, second_source = first.read_bytes(), second.read_bytes()
    processed, second_processed = output.read_bytes(), second_output.read_bytes()
    unlink, rmdir = Path.unlink, Path.rmdir
    marker = tmp_path / JOURNAL

    def block_unlink(path, *args, **kwargs):
        if path == tmp_path / blocked_path:
            raise PermissionError("synthetic committed cleanup denial")
        return unlink(path, *args, **kwargs)

    def block_rmdir(path, *args, **kwargs):
        if path == tmp_path / blocked_path:
            raise PermissionError("synthetic committed cleanup denial")
        return rmdir(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", block_unlink)
        patch.setattr(Path, "rmdir", block_rmdir)
        backup, changed = promote_processed_pages(tmp_path, [first])
        assert changed == (first,)
        assert first.read_bytes() == processed
        assert (backup / first.name).read_bytes() == first_source
        assert set(ProjectState.open(tmp_path).images) == {first, second}
        assert json.loads(marker.read_text())["state"] == "committed"
        with pytest.raises(RuntimeError, match="清理尚未完成"):
            promote_processed_pages(tmp_path, [second])
        assert second.read_bytes() == second_source
        assert not (backup / second.name).exists()

    assert set(ProjectState.open(tmp_path).images) == {first, second}
    assert not marker.exists()
    promote_processed_pages(tmp_path, [second])
    assert first.read_bytes() == processed and second.read_bytes() == second_processed
    assert (backup / first.name).read_bytes() == first_source
    assert (backup / second.name).read_bytes() == second_source


def test_committed_promotion_with_changed_original_backup_is_not_treated_as_cleanup(tmp_path, monkeypatch):
    from picture_capture.models import ProjectState
    from picture_capture.preprocess.promotion_recovery import JOURNAL

    first, output, _ = _page_pair(tmp_path, "001.bmp")
    marker = tmp_path / JOURNAL
    unlink = Path.unlink

    def retain_marker(path, *args, **kwargs):
        if path == marker:
            raise PermissionError("synthetic committed cleanup denial")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", retain_marker)
    backup, _ = promote_processed_pages(tmp_path, [first])
    (backup / first.name).write_bytes(b"unverified original")
    with pytest.raises(RuntimeError, match="Committed promotion contents changed"):
        ProjectState.open(tmp_path)
    assert marker.is_file()
    assert first.read_bytes() == output.read_bytes()
    assert (backup / first.name).read_bytes() == b"unverified original"
