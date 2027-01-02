"""Bounded reference word parsing preserves the ordinary stream semantics."""
from io import BytesIO, TextIOWrapper
import pytest

from picture_capture import models
from picture_capture.text import encoding


@pytest.mark.parametrize("chunk_size", [1, 2, 7, 64, 262144])
@pytest.mark.parametrize("codec", ["utf-8", "utf-8-sig", "utf-16", "utf-32"])
def test_noncomment_blocks_preserve_unicode_and_line_boundaries(chunk_size, codec):
    text = ("  'comment\r\n \t\r詞𠯩\n\u2003語\u2003\r\n"
            "a\u2028b\u2029c\x85d\x0be\n\x00inside\n"
            + "長" * 101 + "\r"
            + " 'long comment " + "字" * 105 + "\n"
            + "尾𠯩 ")
    data = text.encode(codec)
    with TextIOWrapper(BytesIO(data), encoding=codec, newline=None) as handle:
        expected = [line for raw in handle
                    if (line := raw.strip()) and not line.startswith("'")]
    with TextIOWrapper(BytesIO(data), encoding=codec, newline=None) as handle:
        assert encoding._read_noncomment_blocks(handle, chunk_size=chunk_size) == expected


@pytest.mark.parametrize("codec", ["utf-8", "utf-8-sig", "utf-16", "utf-32", "gb18030", "big5"])
def test_project_word_reader_matches_detected_iterator(tmp_path, codec):
    path = tmp_path / "wordslist.txt"
    path.write_bytes(("  '注釋\r\n詞典\r\n中文\n  語  \r\n" * 2000 + "末尾").encode(codec))
    expected = [line for raw in encoding.iter_text_lines_detected(path)
                if (line := raw.strip()) and not line.startswith("'")]
    assert models.read_noncomment_lines(path) == expected


def test_alternate_encoding_detector_and_iterator_are_preserved(tmp_path, monkeypatch):
    path = tmp_path / "wordslist.txt"
    path.write_bytes("café\r\n 'comment\r\nfin".encode("cp1252"))
    calls = []
    monkeypatch.setattr(encoding, "detect_text_file_encoding",
                        lambda target: calls.append(target) or "cp1252")
    assert models.read_noncomment_lines(path) == ["café", "fin"]
    assert calls == [path]
    monkeypatch.setattr(encoding, "iter_text_lines_detected",
                        lambda target: iter(["  替代𠯩 ", " 'comment", "\n"]))
    assert models.read_noncomment_lines(path) == ["替代𠯩"]


def test_reading_is_bounded_and_handles_a_long_single_line():
    class Stream:
        def __init__(self):
            self.blocks = iter(["長" * 1024] * 200 + ["尾"])
        def read(self, size):
            assert size == 1024
            return next(self.blocks, "")
    assert encoding._read_noncomment_blocks(Stream(), chunk_size=1024) == ["長" * 204800 + "尾"]
