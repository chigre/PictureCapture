"""Preserve exact Unicode reference records across comment-free chunks."""
import io
import random

import pytest

from picture_capture.text.encoding import _read_noncomment_blocks, read_noncomment_text_lines


def _expected(handle):
    return [line for raw in handle if (line := raw.strip()) and not line.startswith("'")]


@pytest.mark.parametrize("chunk_size", [1, 2, 3, 7, 19, 128, 262144])
# Keep escaped Unicode payloads out of PYTEST_CURRENT_TEST on Windows.
@pytest.mark.parametrize("text", [
    "甲𠯩\n乙\n甲𠯩\n", " \n\t\n甲𠯩\u3000\n\u00a0乙\u0085\n",
    "'" + "字" * 2000 + "\n甲\n𠯩", " 'comment\r\n𠯩\r甲\nword'内\n",
    "甲\u2028乙\n𠯩\u2029丙\n甲\x1c乙\n", "a\n\nASCII\n", "",
    "甲" * 5000 + "\n 'skip\n 𠯩 " + "字" * 5000,
], ids=["unicode", "whitespace", "long-comment", "mixed-newlines",
        "unicode-separators", "ascii", "empty", "long-records"])
def test_chunk_optimization_preserves_line_semantics(chunk_size, text):
    data = text.encode("utf-8")
    with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline=None) as handle:
        expected = _expected(handle)
    with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline=None) as handle:
        assert _read_noncomment_blocks(handle, chunk_size=chunk_size) == expected


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32", "gb18030"])
def test_reference_word_read_keeps_unicode_order_duplicates_and_source_bytes(tmp_path, encoding):
    text = ("字典𠯩\r\n字典\r'comment\n 字典𠯩\u3000\n\n") * 18000
    path = tmp_path / "wordslist.txt"
    data = text.encode(encoding)
    path.write_bytes(data)
    assert read_noncomment_text_lines(path) == ["字典𠯩", "字典", "字典𠯩"] * 18000
    assert path.read_bytes() == data


def test_comment_free_and_mixed_chunk_boundaries_against_line_iteration():
    rng = random.Random(128)
    alphabet = list("a' \t\n\r\v\f甲𠯩\u2028\u2029\x1c\x85\u00a0\u200b\x00\U0001f600")
    for _ in range(1000):
        text = "".join(rng.choices(alphabet, k=rng.randrange(0, 1000)))
        data = text.encode("utf-8")
        with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline=None) as handle:
            expected = _expected(handle)
        with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline=None) as handle:
            assert _read_noncomment_blocks(handle, chunk_size=rng.randrange(1, 129)) == expected
