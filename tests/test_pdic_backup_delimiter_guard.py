from pathlib import Path

import pytest

from picture_capture.io.formats import write_pdic
from picture_capture.models import Entry
from picture_capture.proofreading.pdic_restore import parse_merged_pdic_text


def _record(tmp_path: Path, pages: tuple[str, str, str]) -> str:
    path = tmp_path / "backup.pdic"
    write_pdic(path, [Entry(word="詞", x=21, y=46)], 100, pages)
    return path.read_text(encoding="utf-8")


def test_existing_hash_name_cannot_be_attributed_to_shorter_page(tmp_path):
    text = _record(tmp_path, ("scan#section", "scan", "next"))
    assert "scan#section#scan#next" in text
    with pytest.raises(ValueError, match="scan#section"):
        parse_merged_pdic_text(text, ["scan", "scan#section", "next"])


def test_distinct_extended_legacy_row_and_valid_neighbor_still_restore(tmp_path):
    base = _record(tmp_path, ("scan", "@", "next"))
    extended = base.rstrip("\n") + "#legacy\n"
    mapping, counts = parse_merged_pdic_text(extended, ["scan", "scan#section", "next"])
    assert counts == {"records": 1, "matched": 1, "unmatched": 0}
    assert [entry.word for entry in mapping["scan"]] == ["詞"]
    assert mapping["scan#section"] == []


def test_unrelated_hash_named_page_does_not_block_valid_backup(tmp_path):
    text = _record(tmp_path, ("scan", "prefix#inner", "next"))
    mapping, counts = parse_merged_pdic_text(text, ["scan", "prefix#inner", "next"])
    assert counts["matched"] == 1
    assert len(mapping["scan"]) == 1
