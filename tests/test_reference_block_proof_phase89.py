"""Exact bulk proof for the startup Review reference index."""
import random

import pytest

from picture_capture.ui.review_reference_workflow import (
    _BULK_REFERENCE_INELIGIBLE, _CANONICAL_REFERENCE_WORD,
    _bulk_sorted_reference, _canonical_reference_block,
)


@pytest.mark.parametrize("block", [
    [], ["a", "123", "abc123"], ["a", ""], ["", "a"], ["a", "B"],
    ["a", "汉"], ["汉", "a"], ["a", "é"], ["a", "Ａ"], ["a", "１"],
    ["a", "𠯩"], ["a", "a b"], ["a", "a\n"], ["a", "a\x00"],
    ["a" * 300000], ["a" * 300000 + " "],
])
def test_bulk_proof_matches_existing_regex(block):
    assert _canonical_reference_block(block) == all(map(_CANONICAL_REFERENCE_WORD, block))


def test_seeded_mixed_unicode_blocks():
    rng = random.Random(20261227)
    chars = "abcXYZ0123汉字éßＡ１\n\r\t\x00_𠯩\u0301"
    for _ in range(1000):
        words = ["".join(rng.choices(chars, k=rng.randrange(10)))
                 for _ in range(rng.randrange(20))]
        assert _canonical_reference_block(words) == all(map(_CANONICAL_REFERENCE_WORD, words))


@pytest.mark.parametrize("compact", [False, True])
def test_sorted_index_positions_and_snapshot(compact):
    words = [f"word{i:06}" for i in range(20000)]
    keys, exact, positions, sorted_keys, order = _bulk_sorted_reference(words, None, compact=compact)
    assert list(keys) == list(sorted_keys) == words
    assert list(order) == list(range(len(words)))
    for i in (0, 8191, 8192, 19999):
        assert exact[words[i]] == i and positions[words[i]] == [i]
    words[8192] = "changed"
    assert keys[8192] == "word008192"


@pytest.mark.parametrize("fault", ["duplicate", "out_of_order", "uppercase", "empty", "combining"])
def test_late_ineligible_word_cannot_enter_compact_index(fault):
    words = [f"word{i:06}" for i in range(20000)]
    words[-1] = {"duplicate": words[-2], "out_of_order": "abc", "uppercase": "WORD",
                 "empty": "", "combining": "word\u0301"}[fault]
    assert _bulk_sorted_reference(words, None, compact=True) is _BULK_REFERENCE_INELIGIBLE


def test_cancellation_between_proof_blocks():
    calls = iter([False, True])
    assert _bulk_sorted_reference([f"word{i:06}" for i in range(20000)],
                                  lambda: next(calls), compact=True) is None
