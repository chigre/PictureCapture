"""Bounded ASCII wordlist fast path must preserve text-stream semantics."""
from io import BytesIO, StringIO, TextIOWrapper
import random

import pytest

from picture_capture.text.encoding import _read_noncomment_blocks


def _reference(handle):
    return [line for raw in handle if (line := raw.strip()) and not line.startswith("'")]


@pytest.mark.parametrize("chunk_size", [1, 2, 7, 64, 262144])
def test_ascii_all_control_characters_and_unicode_boundaries(chunk_size):
    value = "\n".join(["", "alpha", "'comment", "  'comment", "don't", " x y ",
                       "é\u2028字", "\ufeffheadword", "\x00entry", " \t", "last"]
                      + [f"{chr(i)}\r\n{chr(i)}a{chr(i)}" for i in range(128)]
                      + ["\u0085word\u00a0", "\u2003word\u3000", "last"])
    assert _read_noncomment_blocks(StringIO(value, newline=None), chunk_size=chunk_size) == _reference(
        StringIO(value, newline=None))


def test_random_ascii_and_mixed_fragments():
    rng = random.Random(20261227)
    for _ in range(5000):
        chars = rng.choice(["abc012\n\n\n", "abc012\n\r\t\x1c'", "abc字é\u2028\u00a0\n\r'", "".join(map(chr, range(128)))])
        value = "".join(rng.choices(chars, k=rng.randrange(200)))
        size = rng.randrange(1, 80)
        assert _read_noncomment_blocks(StringIO(value, newline=None), chunk_size=size) == _reference(
            StringIO(value, newline=None))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32", "gb18030", "big5"])
def test_actual_decoder_streams_preserve_records(encoding):
    data = ("字\r\n'comment\r alpha\n\n詞\r\n" + "word0123\n" * 40000 + "last").encode(encoding)
    with TextIOWrapper(BytesIO(data), encoding=encoding, newline=None) as stream:
        expected = _reference(stream)
    with TextIOWrapper(BytesIO(data), encoding=encoding, newline=None) as stream:
        assert _read_noncomment_blocks(stream) == expected


@pytest.mark.parametrize("prefix", ["  '", "字", "\u3000", "'", "a"])
def test_long_carried_fragment_not_accepted_by_later_ascii_proof(prefix):
    value = prefix + "a" * 800000 + "\nword\n\nlast"
    assert _read_noncomment_blocks(StringIO(value), chunk_size=262144) == _reference(StringIO(value))
