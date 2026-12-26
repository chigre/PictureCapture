from pathlib import Path

import pytest

from picture_capture.io.formats import parse_pdic_bytes, serialize_pdic_text
from picture_capture.models import Entry


@pytest.mark.parametrize("separator", [
    "\n", "\r", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029",
])
def test_pdics_writer_fields_cannot_split_into_extra_records(separator):
    encoded = serialize_pdic_text(
        [Entry(f" 甲#{separator}乙 ", 10, 20), Entry("正常\t保留", 30, 40)],
        100, ("001", "@", "002"),
    )
    assert encoded.splitlines() == [
        "甲＃ 乙#10#20#10#20#001#@#002",
        "正常\t保留#30#40#30#40#001#@#002",
    ]
    parsed = parse_pdic_bytes(Path("001.pdic"), encoded.encode("utf-8"))
    assert [(row.word, row.x, row.y) for row in parsed] == [
        ("甲＃ 乙", 10, 20), ("正常\t保留", 30, 40),
    ]


def test_pdic_reader_keeps_bad_existing_records_strict():
    with pytest.raises(ValueError, match="第 2 行不是有效的 PDIC 记录"):
        parse_pdic_bytes(Path("001.pdic"), "甲#10#20\u2028不是词条\n".encode("utf-8"))
