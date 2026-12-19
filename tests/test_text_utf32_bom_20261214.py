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


def test_streamed_words_use_one_open_and_close_on_early_exit(tmp_path, monkeypatch):
    from pathlib import Path
    path = tmp_path / "wordlist.txt"
    path.write_bytes("字典\r\n第二行\n最後".encode("utf-8"))
    native = Path.open
    opened = []
    def observe(self, *args, **kwargs):
        handle = native(self, *args, **kwargs)
        if self == path:
            opened.append(handle)
        return handle
    monkeypatch.setattr(Path, "open", observe)
    lines = iter_text_lines_detected(path)
    assert next(lines) == "字典\n"
    assert len(opened) == 1 and not opened[0].closed
    lines.close()
    assert opened[0].closed
    opened.clear()
    assert list(iter_text_lines_detected(path)) == ["字典\n", "第二行\n", "最後"]
    assert len(opened) == 1 and opened[0].closed


def test_streamed_words_keep_injected_encoding_detector(tmp_path, monkeypatch):
    from picture_capture.text import encoding
    path = tmp_path / "legacy.txt"
    path.write_bytes(b"\xe9\r\n")
    calls = []
    monkeypatch.setattr(encoding, "detect_text_file_encoding",
                        lambda source: calls.append(source) or "cp1252")
    assert list(encoding.iter_text_lines_detected(path)) == ["é\n"]
    assert calls == [path]
