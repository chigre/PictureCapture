"""Verify complete PicDic pair publication and recoverable failures."""
import os
import zipfile

import pytest

from picture_capture.io import picdic as owner
from picture_capture.persistence.project_storage import qt_root


@pytest.mark.parametrize("has_old", [False, True])
@pytest.mark.parametrize("fault", ["noop", "before", "after"])
def test_picdic_second_publication_failure_preserves_previous_pair(tmp_path, monkeypatch, has_old, fault):
    pww = qt_root(tmp_path) / "PWW"
    pww.mkdir(parents=True)
    crop = pww / "word.png"
    crop.write_bytes(b"old crop")
    manifest = pww / "001.PWWords"
    manifest.write_text("001|1|old lemma|word.png\n", encoding="utf-8")
    dsl, archive, _, _ = owner.build_picdic_package(tmp_path)
    previous = (dsl.read_bytes(), archive.read_bytes())
    if not has_old:
        dsl.unlink()
        archive.unlink()
    crop.write_bytes(b"new crop")
    manifest.write_text("001|1|new lemma|word.png\n", encoding="utf-8")
    real_replace = os.replace

    def replace(source, target):
        if target == archive and source.name.endswith(".tmp"):
            if fault == "noop":
                return
            if fault == "after":
                real_replace(source, target)
            raise OSError("injected publication fault")
        real_replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(owner.os, "replace", replace)
        with pytest.raises((RuntimeError, OSError)):
            owner.build_picdic_package(tmp_path)
    if has_old:
        assert (dsl.read_bytes(), archive.read_bytes()) == previous
    else:
        assert not dsl.exists() and not archive.exists()
    assert not list(dsl.parent.glob(".*.bak"))
    assert not list(dsl.parent.glob(".*.tmp"))
    new_dsl, new_zip, words, images = owner.build_picdic_package(tmp_path)
    assert (words, images) == (1, 1)
    assert "new lemma" in new_dsl.read_text(encoding="utf-8-sig")
    with zipfile.ZipFile(new_zip) as zf:
        assert zf.namelist() == ["word.png"]
        assert zf.read("word.png") == b"new crop"


def test_foreign_publication_target_is_not_deleted_and_old_backup_is_retained(tmp_path, monkeypatch):
    pww = qt_root(tmp_path) / "PWW"
    pww.mkdir(parents=True)
    (pww / "word.png").write_bytes(b"crop")
    (pww / "001.PWWords").write_text("001|1|word|word.png\n", encoding="utf-8")
    dsl, archive, _, _ = owner.build_picdic_package(tmp_path)
    old_archive = archive.read_bytes()
    old_dsl = dsl.read_bytes()
    real_replace = os.replace

    def replace(source, target):
        real_replace(source, target)
        if target == archive and source.name.endswith(".tmp"):
            foreign = tmp_path / "foreign"
            foreign.write_bytes(b"foreign version")
            real_replace(foreign, target)

    monkeypatch.setattr(owner.os, "replace", replace)
    with pytest.raises(RuntimeError, match="rollback is unconfirmed") as exc:
        owner.build_picdic_package(tmp_path)
    assert exc.value.publication_error is not None
    assert exc.value.rollback_errors
    assert archive.read_bytes() == b"foreign version"
    assert dsl.read_bytes() == old_dsl
    backups = list(archive.parent.glob(f".{archive.name}.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == old_archive

@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("kind", ["target_dir", "stage_dir", "stage_missing",
                                  "backup_file", "backup_dir"])
def test_pair_preflight_refuses_invalid_paths_without_moving_either_output(tmp_path, monkeypatch, index, kind):
    pairs = [(tmp_path / f"{i}.tmp", tmp_path / f"{i}.out", tmp_path / f"{i}.bak")
             for i in range(2)]
    for stage, target, backup in pairs:
        stage.write_bytes(b"new")
        target.write_bytes(b"old")
    stage, target, backup = pairs[index]
    if kind == "target_dir":
        target.unlink()
        target.mkdir()
        (target / "keep").write_bytes(b"do not remove")
    elif kind == "stage_dir":
        stage.unlink()
        stage.mkdir()
    elif kind == "stage_missing":
        stage.unlink()
    elif kind == "backup_file":
        backup.write_bytes(b"previous recovery copy")
    elif kind == "backup_dir":
        backup.mkdir()

    def snapshot():
        return {path.relative_to(tmp_path).as_posix():
                ("directory" if path.is_dir() else path.read_bytes())
                for path in tmp_path.rglob("*")}

    before = snapshot()
    monkeypatch.setattr(owner.os, "replace",
                        lambda *_: pytest.fail("preflight must precede all moves"))
    with pytest.raises(RuntimeError, match="PicDic"):
        owner._publish_picdic_pair(pairs)
    assert snapshot() == before
