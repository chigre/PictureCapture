"""An altered temporary payload must not become the verification baseline."""
import os

import pytest

from picture_capture.io.formats import native_text_bytes, write_text_atomic
from picture_capture.models import AppSettings


@pytest.mark.parametrize("kind", ["text", "settings"])
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("fault", ["empty", "corrupt", "append"])
def test_damaged_stage_cannot_publish(tmp_path, monkeypatch, kind, existing, fault):
    target = tmp_path / ("settings.json" if kind == "settings" else "page.PDIC")
    if existing:
        if kind == "settings":
            AppSettings(crop_width_percent=44.0).to_json(target)
        else:
            target.write_bytes(b"old")
    before = target.read_bytes() if target.exists() else None
    native_fsync = os.fsync

    def change(fd):
        native_fsync(fd)
        stage, = tmp_path.glob(f".{target.name}.*.tmp")
        with stage.open("ab" if fault == "append" else "wb") as stream:
            stream.write(b"" if fault == "empty" else b"bad")

    monkeypatch.setattr(os, "fsync", change)
    with pytest.raises(RuntimeError, match="staging"):
        if kind == "text":
            write_text_atomic(target, "新词\n")
        else:
            AppSettings(crop_width_percent=61.0).to_json(target)
    assert (target.read_bytes() if target.exists() else None) == before
    assert not list(tmp_path.glob(".*.tmp"))
    if kind == "settings" and existing:
        assert AppSettings.from_json(target).crop_width_percent == 44.0


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32",
                                      "gb18030", "big5", "iso2022_jp"])
@pytest.mark.parametrize("text", ["", "字\nA\r\nB"])
def test_native_encoding_and_newline_bytes_preserved(tmp_path, encoding, text):
    target = tmp_path / "text"
    write_text_atomic(target, text, encoding=encoding)
    assert target.read_bytes() == native_text_bytes(text, encoding=encoding)


def test_settings_normal_publication_roundtrip(tmp_path):
    target = tmp_path / "settings.json"
    AppSettings(crop_width_percent=61.0).to_json(target)
    assert AppSettings.from_json(target).crop_width_percent == 61.0
