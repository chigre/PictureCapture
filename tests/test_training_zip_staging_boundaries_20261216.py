"""Training ZIP staging inventory and interruption boundaries."""
import errno
from pathlib import Path
from zipfile import ZipFile

import pytest

from picture_capture.training import zip_publish as owner


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("kind", ["file", "directory", "dangling"])
def test_staging_links_never_archive_external_data(tmp_path, existing, kind):
    stage = tmp_path / "stage"
    stage.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "private.txt"
    secret.write_bytes(b"not part of staging")
    target = tmp_path / "dataset.zip"
    if existing:
        target.write_bytes(b"previous archive")
    link = stage / "link"
    destination = {"file": secret, "directory": outside,
                   "dangling": outside / "missing"}[kind]
    try:
        link.symlink_to(destination, target_is_directory=kind == "directory")
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks unavailable: {type(exc).__name__}")
    with pytest.raises(OSError):
        owner.make_training_zip(stage, target)
    assert secret.read_bytes() == b"not part of staging"
    assert link.is_symlink()
    if existing:
        assert target.read_bytes() == b"previous archive"
    else:
        assert not target.exists()
    assert not list(tmp_path.glob(".*.tmp"))


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("when", ["write", "validate"])
def test_new_staging_member_prevents_publication(tmp_path, monkeypatch, existing, when):
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "a.txt").write_bytes(b"a")
    target = tmp_path / "dataset.zip"
    if existing:
        target.write_bytes(b"previous archive")
    late = stage / "late.txt"
    if when == "write":
        real_write = ZipFile.write

        def write(archive, *args, **kwargs):
            result = real_write(archive, *args, **kwargs)
            late.write_bytes(b"new member")
            return result

        monkeypatch.setattr(ZipFile, "write", write)
    else:
        real_validate = owner._validate_training_manifest

        def validate(archive, *, required):
            real_validate(archive, required=required)
            late.write_bytes(b"new member")

        monkeypatch.setattr(owner, "_validate_training_manifest", validate)
    with pytest.raises(OSError):
        owner.make_training_zip(stage, target)
    assert late.read_bytes() == b"new member"
    if existing:
        assert target.read_bytes() == b"previous archive"
    else:
        assert not target.exists()
    assert not list(tmp_path.glob(".*.tmp"))


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit])
def test_interrupted_zip_write_cleans_staging(tmp_path, monkeypatch, error):
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "a.txt").write_bytes(b"a")
    target = tmp_path / "dataset.zip"
    target.write_bytes(b"previous archive")
    real_write = ZipFile.write

    def write(archive, *args, **kwargs):
        real_write(archive, *args, **kwargs)
        raise error("interrupted")

    monkeypatch.setattr(ZipFile, "write", write)
    with pytest.raises(error):
        owner.make_training_zip(stage, target)
    assert target.read_bytes() == b"previous archive"
    assert not list(tmp_path.glob(".*.tmp"))


def test_cleanup_denial_preserves_original_error(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "a.txt").write_bytes(b"a")
    target = tmp_path / "dataset.zip"
    target.write_bytes(b"previous archive")
    real_unlink = Path.unlink

    def deny(path, *args, **kwargs):
        if path.suffix == ".tmp" and path.exists():
            raise PermissionError(errno.EACCES, "cleanup denied")
        return real_unlink(path, *args, **kwargs)

    def write(*args, **kwargs):
        raise OSError("archive write failed")

    monkeypatch.setattr(Path, "unlink", deny)
    monkeypatch.setattr(ZipFile, "write", write)
    with pytest.raises(OSError, match="archive write failed"):
        owner.make_training_zip(stage, target)
    assert target.read_bytes() == b"previous archive"
    for path in tmp_path.glob(".*.tmp"):
        real_unlink(path)


def test_stable_nested_inventory_preserves_member_bytes(tmp_path):
    stage = tmp_path / "stage"
    stage.mkdir()
    files = {"a.txt": b"a", "nested/中文.txt": "詞條".encode()}
    for name, data in files.items():
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (stage / "empty").mkdir()
    output = owner.make_training_zip(stage, tmp_path / "dataset.zip")
    with ZipFile(output) as archive:
        assert {name: archive.read(name) for name in archive.namelist()} == files
    assert not list(tmp_path.glob(".*.tmp"))
