"""Exact-byte settings verification, atomic Profile and PDIC metadata guards."""
from dataclasses import replace
from pathlib import Path
import json

import pytest

from picture_capture import models
from picture_capture.models import AppSettings, Entry
from picture_capture.profile.dictionary import write_project_profile
from picture_capture.io.formats import serialize_pdic_text, parse_pdic_bytes, write_pdic


def test_settings_noop_replace_cannot_report_success(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    AppSettings().to_json(path)
    original = path.read_bytes()
    monkeypatch.setattr(models.os, "replace", lambda *_args: None)
    with pytest.raises(RuntimeError, match="could not be verified"):
        replace(AppSettings(), character_height=33).to_json(path)
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".*.tmp"))


def test_settings_foreign_replace_is_not_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    AppSettings().to_json(path)
    actual = models.os.replace
    foreign = b'{"foreign": true}'
    def replace_then_foreign(source, target):
        actual(source, target)
        Path(target).write_bytes(foreign)
    monkeypatch.setattr(models.os, "replace", replace_then_foreign)
    with pytest.raises(RuntimeError, match="could not be verified"):
        replace(AppSettings(), character_height=33).to_json(path)
    assert path.read_bytes() == foreign


def test_profile_atomic_failure_retains_prior_bytes(tmp_path, monkeypatch):
    path = tmp_path / "dictionary_profile.json"
    settings = AppSettings()
    write_project_profile(path, settings, force=True)
    before = path.read_bytes()
    def fail(*args):
        raise OSError("injected replace failure")
    monkeypatch.setattr(models.os, "replace", fail)
    with pytest.raises(OSError, match="injected"):
        write_project_profile(path, replace(settings, columns=3), force=True)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".*.tmp"))


def test_profile_unchanged_and_legacy_not_replaced(tmp_path, monkeypatch):
    path = tmp_path / "dictionary_profile.json"
    settings = AppSettings()
    write_project_profile(path, settings, force=True)
    original = path.read_bytes()
    def fail(*args):
        pytest.fail("unchanged or read-only legacy Profile was replaced")
    monkeypatch.setattr(models.os, "replace", fail)
    write_project_profile(path, settings, force=True)
    assert path.read_bytes() == original
    path.write_text('{"format":"legacy"}', encoding="utf-8")
    write_project_profile(path, settings)
    assert json.loads(path.read_text()) == {"format": "legacy"}


@pytest.mark.parametrize("index,token", [(0, "a\r"), (1, "a\n"), (2, "a\u2028b"), (0, "")])
def test_unrepresentable_page_token_does_not_replace_pdic(tmp_path, index, token):
    path = tmp_path / "page.pdic"
    path.write_bytes(b"existing#1#2\n")
    pages = ["001", "@", "003"]
    pages[index] = token
    with pytest.raises(ValueError, match="page identifier"):
        write_pdic(path, [Entry(word="啁𠯩", x=15, y=32)], 200, tuple(pages))
    assert path.read_bytes() == b"existing#1#2\n"


@pytest.mark.parametrize("pages", [
    ("scan#section", "scan", "next"),
    ("scan", "prefix#inner", "next"),
    ("scan", "@", "next#inner"),
])
def test_literal_hash_page_metadata_keeps_legacy_bytes(tmp_path, pages):
    # Do not impose a new filename format or break an otherwise editable
    # neighbour. The historical merged-backup ambiguity tests still apply.
    path = tmp_path / "page.pdic"
    entry = Entry(word="詞", x=21, y=46)
    write_pdic(path, [entry], 100, pages)
    assert path.read_text(encoding="utf-8") == "詞#21#46#21#46#" + "#".join(pages) + "\n"


def test_safe_unicode_page_identity_and_word_roundtrip(tmp_path):
    pages = ("甲𠯩", "前一頁", "@")
    text = serialize_pdic_text([Entry(word="啁𠯩#a\u2028b", x=15, y=32)], 200, pages)
    row, = parse_pdic_bytes(tmp_path / "page.pdic", text.encode("utf-8"))
    assert (row.word, row.x, row.y) == ("啁𠯩＃a b", 15, 32)
    assert (row.current_page, row.previous_page, row.next_page) == pages


def test_display_normalization_is_edit_scoped_and_partial_save_warning_present():
    from picture_capture.ui.settings import field_form_runtime
    source = Path(field_form_runtime.__file__).read_text(encoding="utf-8")
    assert 'if "review_zoom_percent" in edited_fields:' in source
    assert "if name in edited_fields:" in source
    assert "部分配置文件可能已写入" in source
    assert 'publication_stage = "项目 Profile"' in source
