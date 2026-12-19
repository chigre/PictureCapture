"""Longest BOM wins for full and streaming user text reads."""
import codecs
import io

import pytest

from picture_capture.text.encoding import (
    decode_text_bytes, read_text_detected, detect_text_file_encoding,
    iter_text_lines_detected,
)


@pytest.mark.parametrize("bom,encoding", [
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
])
@pytest.mark.parametrize("text", ["", "alpha", "中國詞條", "a😀b",
                                  "a\r\nb\rc\n", "漢字"*6000+"\nend"],
                         ids=["empty", "ascii", "cjk", "non-bmp", "newlines", "long"])
def test_utf32_bom_decodes_identically_in_full_and_streaming_read(tmp_path, bom, encoding, text):
    path = tmp_path / "words.txt"
    payload = bom + text.encode(encoding)
    path.write_bytes(payload)
    assert decode_text_bytes(payload) == (text, "utf-32")
    assert read_text_detected(path) == (text, "utf-32")
    assert detect_text_file_encoding(path, sample_size=4097) == "utf-32"
    assert list(iter_text_lines_detected(path)) == list(io.StringIO(text, newline=None))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16",
                                     "utf-16-le", "utf-16-be", "gb18030", "big5"])
def test_legacy_text_import_remains_readable(tmp_path, encoding):
    text = "中國詞條\r\n中國"
    path = tmp_path / "words.txt"
    # Without a BOM, short all-CJK UTF-16 can be indistinguishable from
    # legacy byte encodings. Keep explicit endian tests deterministic.
    bom = {"utf-16-le": codecs.BOM_UTF16_LE,
           "utf-16-be": codecs.BOM_UTF16_BE}.get(encoding, b"")
    path.write_bytes(bom + text.encode(encoding))
    assert read_text_detected(path)[0] == text
    assert list(iter_text_lines_detected(path)) == ["中國詞條\n", "中國"]


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
def test_bomless_utf16_with_ascii_delimiters_remains_readable(tmp_path, encoding):
    text = "000001\t中國詞條\r\n000002\t中國"
    path = tmp_path / "words.txt"
    path.write_bytes(text.encode(encoding))
    assert read_text_detected(path) == (text, encoding)
    assert detect_text_file_encoding(path) == encoding
    assert list(iter_text_lines_detected(path)) == ["000001\t中國詞條\n", "000002\t中國"]
