"""Preserve OCR cache write failures and clean interrupted staging files."""
import errno
from pathlib import Path

import pytest

from picture_capture.ocr import paddle_cache_storage as owner


@pytest.mark.parametrize("stage", ["fsync", "replace", "interrupt"])
@pytest.mark.parametrize("deny_cleanup", [False, True])
def test_atomic_cache_failure_preserves_primary_error(tmp_path, monkeypatch, stage, deny_cleanup):
    target = tmp_path / "cache.json"
    target.write_bytes(b"previous cache")
    failure = KeyboardInterrupt() if stage == "interrupt" else OSError(errno.EIO, "primary error")
    unlink = Path.unlink

    def fail(*args, **kwargs):
        raise failure

    def cleanup(path, *args, **kwargs):
        if deny_cleanup and path.parent == tmp_path and path.name.startswith(".cache.json."):
            raise PermissionError(errno.EACCES, "cleanup denied")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "unlink", cleanup)
        scoped.setattr(owner.os, "replace" if stage == "replace" else "fsync", fail)
        with pytest.raises(type(failure)) as caught:
            owner.atomic_write_text_impl(target, "新缓存")
        assert caught.value is failure
        assert target.read_bytes() == b"previous cache"
    remaining = list(tmp_path.glob(".cache.json.*.tmp"))
    assert len(remaining) == int(deny_cleanup)
    for path in remaining:
        path.unlink()
    owner.atomic_write_text_impl(target, "新缓存")
    assert target.read_text(encoding="utf-8") == "新缓存"
    assert not list(tmp_path.glob(".cache.json.*.tmp"))


def test_atomic_cache_success_has_no_temporary_file(tmp_path):
    target = tmp_path / "cache.json"
    owner.atomic_write_text_impl(target, "詞條")
    assert target.read_bytes() == "詞條".encode()
    assert list(tmp_path.iterdir()) == [target]
