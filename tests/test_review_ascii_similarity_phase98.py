"""ASCII shortcuts preserve the original Unicode comparison contract."""
import random
import unicodedata

import pytest

from picture_capture.proofreading.text_helpers import _review_similarity_key


def reference(value):
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return "".join(ch for ch in text if not ch.isspace()
                   and not unicodedata.category(ch).startswith(("P", "Z")))


def test_all_ascii_bytes_and_symbols():
    for ch in map(chr, range(128)):
        assert _review_similarity_key(ch) == reference(ch)
    value = "".join(map(chr, range(128)))
    assert _review_similarity_key(value) == reference(value)
    assert _review_similarity_key(" A+B=$5! ") == "a+b=$5"


@pytest.mark.parametrize("alphabet", ["ascii", "mixed", "unicode"])
def test_random_words_match_historical_categories(alphabet):
    rng = random.Random(20261227)
    ascii_chars = "".join(map(chr, range(128)))
    extra = "éß中英Ａ\u2003\u2028\u0301\u200d\U0001f600\u00a0"
    chars = {"ascii": ascii_chars, "mixed": ascii_chars + extra, "unicode": extra}[alphabet]
    for _ in range(3000):
        value = "".join(rng.choices(chars, k=rng.randrange(80)))
        assert _review_similarity_key(value) == reference(value)


@pytest.mark.parametrize("value", [None, False, 0, 123, b"A B", "", "Ａ， B!", "Straße", "e\u0301"])
def test_legacy_value_coercion_and_normalization(value):
    assert _review_similarity_key(value) == reference(value)
