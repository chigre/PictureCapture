"""PicDic cannot publish a known mixed-version crop/manifest snapshot."""
import os
from pathlib import Path
import zipfile

import pytest

from picture_capture.io.picdic import build_picdic_package
from picture_capture.persistence.project_storage import qt_root


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("kind", [
    "crop_before", "crop_after", "earlier_crop", "manifest_edit",
    "manifest_add", "manifest_remove", "crop_remove", "crop_replace",
])
def test_picdic_source_change_preserves_previous_product(tmp_path, monkeypatch, existing, kind):
    pww = qt_root(tmp_path) / "PWW"
    pww.mkdir(parents=True)
    a, b = pww / "a.png", pww / "b.png"
    manifest = pww / "001.PWWords"
    a.write_bytes(b"aaa")
    b.write_bytes(b"bbb")
    manifest.write_text("001|1|alpha|a.png\n001|2|beta|b.png\n", encoding="utf-8")
    dsl, archive, _, _ = build_picdic_package(tmp_path)
    previous = dsl.read_bytes(), archive.read_bytes()
    if not existing:
        dsl.unlink()
        archive.unlink()

    def mutate(path, payload):
        stamp = path.stat()
        path.write_bytes(payload)
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    real_write = zipfile.ZipFile.write

    def write(self, filename, *args, **kwargs):
        if Path(filename) == a and kind == "crop_before":
            mutate(a, b"xyz")
        result = real_write(self, filename, *args, **kwargs)
        if Path(filename) == a and kind == "crop_after":
            mutate(a, b"xyz")
        if Path(filename) == b:
            if kind == "earlier_crop":
                mutate(a, b"xyz")
            elif kind == "manifest_edit":
                mutate(manifest, manifest.read_bytes().replace(b"alpha", b"ALPHA"))
            elif kind == "manifest_add":
                (pww / "002.PWWords").write_text("002|1|new|b.png\n", encoding="utf-8")
            elif kind == "manifest_remove":
                manifest.unlink()
            elif kind == "crop_remove":
                a.unlink()
            elif kind == "crop_replace":
                stamp = a.stat()
                replacement = pww / "other"
                replacement.write_bytes(b"xyz")
                os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                os.replace(replacement, a)
        return result

    monkeypatch.setattr(zipfile.ZipFile, "write", write)
    with pytest.raises((RuntimeError, OSError)):
        build_picdic_package(tmp_path)
    if existing:
        assert (dsl.read_bytes(), archive.read_bytes()) == previous
    else:
        assert not dsl.exists() and not archive.exists()
    assert not list(dsl.parent.glob(".*.tmp"))
    assert not list(dsl.parent.glob(".*.bak"))
