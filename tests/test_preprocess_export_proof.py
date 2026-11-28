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
    with pytest.raises(RuntimeError, match="未完成的预处理切换"):
        ProjectState.open(tmp_path)
    with pytest.raises(RuntimeError):
        promote_processed_pages(tmp_path, [second])
