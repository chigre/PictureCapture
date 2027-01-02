"""Exact encoding decisions on null-free and odd-length imported text."""
import pytest

from picture_capture.text.encoding import decode_text_bytes, detect_text_file_encoding


@pytest.mark.parametrize("text", ["", "hello café 中文", "word#1#2#001#@#@", "é", "long text\x00with sparse null"])
def test_utf8_text_without_utf16_null_pattern(tmp_path, text):
    data = text.encode("utf-8")
    path = tmp_path / "sample.txt"
    path.write_bytes(data)
    assert decode_text_bytes(data) == (text, "utf-8")
    assert detect_text_file_encoding(path) == "utf-8"


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
def test_utf16_without_bom_keeps_parity_detection(tmp_path, encoding):
    text = "hello world 123"
    path = tmp_path / "sample.txt"
    data = text.encode(encoding)
    path.write_bytes(data)
    assert decode_text_bytes(data) == (text, encoding)
    assert detect_text_file_encoding(path) == encoding
    path.write_bytes(data[:-1])
    assert detect_text_file_encoding(path) == encoding
    with pytest.raises(UnicodeDecodeError):
        decode_text_bytes(data[:-1])


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-32-be"])
def test_bom_handling_unchanged(tmp_path, encoding):
    import codecs

    data = "test 中文".encode(encoding)
    expected = encoding
    if encoding == "utf-32-be":
        data = codecs.BOM_UTF32_BE + data
        expected = "utf-32"
    path = tmp_path / "sample.txt"
    path.write_bytes(data)
    assert decode_text_bytes(data) == ("test 中文", expected)
    assert detect_text_file_encoding(path) == expected


def test_odd_length_null_ratio_at_threshold(tmp_path):
    # Preserve the odd-length parity denominator (two odd positions).
    data = b"aab\x00c"
    path = tmp_path / "sample.txt"
    path.write_bytes(data)
    # Odd positions 1/2 nulls, therefore UTF-16-LE remains selected.
    assert detect_text_file_encoding(path) == "utf-16-le"
    with pytest.raises(UnicodeDecodeError):
        decode_text_bytes(data)


def test_utf8_and_known_legacy_decoders_do_not_load_optional_detector():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, "-c", """
import sys
from picture_capture.text.encoding import decode_text_bytes, detect_text_file_encoding
from pathlib import Path
from tempfile import TemporaryDirectory
assert "charset_normalizer" not in sys.modules
assert decode_text_bytes("ordinary 字典".encode("utf-8"))[1] == "utf-8"
with TemporaryDirectory() as d:
    p = Path(d) / "wordlist.txt"
    p.write_bytes("字典詞".encode("utf-8"))
    assert detect_text_file_encoding(p) == "utf-8"
assert "charset_normalizer" not in sys.modules
"""], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr


def test_detector_fallback_remains_patchable(monkeypatch):
    from types import SimpleNamespace
    from picture_capture.text import encoding
    calls = []
    monkeypatch.setattr(encoding, "from_bytes",
                        lambda data: calls.append(data) or SimpleNamespace(best=lambda: None))
    data = b"\xff"
    assert encoding.decode_text_bytes(data) == ("ÿ", "cp1252")
    assert calls == [data]
