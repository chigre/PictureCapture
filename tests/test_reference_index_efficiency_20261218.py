"""Reference index parity and logarithmic duplicate lookup."""
import random
import unicodedata
from types import SimpleNamespace

import pytest

from picture_capture.ui import review_reference_workflow as owner


DEPS = SimpleNamespace(unicodedata=unicodedata)


def reference(words):
    keys = []
    exact, positions = {}, {}
    for i, word in enumerate(words):
        text = unicodedata.normalize("NFKD", word.casefold().strip())
        keys.append("".join(ch for ch in text if not unicodedata.combining(ch) and ch.isalnum()))
        key = word.strip().casefold()
        exact.setdefault(key, i)
        positions.setdefault(key, []).append(i)
    order = sorted(range(len(keys)), key=keys.__getitem__)
    return keys, exact, positions, [keys[i] for i in order], order


@pytest.mark.parametrize("kind", ["empty", "sorted", "unique", "duplicates", "mixed"])
@pytest.mark.parametrize("size", [1, 17, 1000])
def test_index_values_and_stable_ties(kind, size):
    rng = random.Random(541)
    base = [" 語 ", "語", " École!", "école!", " Straße ", "STRASSE", "臺Ｗｏｒｄ０９",
            "啁𠯩", "مرحَبًا", "Γειά", "がな", "한글", "ऋषि", "k\u0301_文", "", " \u2003 "]
    if kind == "empty":
        words = []
    elif kind == "sorted":
        words = [f"字{i:06}" for i in range(size)]
    elif kind == "unique":
        words = [f"字{i:06}" for i in range(size)]
        rng.shuffle(words)
    elif kind == "duplicates":
        words = [rng.choice(base) for _ in range(size)]
    else:
        words = [rng.choice(base) + str(i % 5) for i in range(size)]
    before = words.copy()
    assert owner._build_reference_indices(words, DEPS) == reference(words)
    assert words == before


def test_index_normalizes_each_distinct_exact_spelling_once():
    calls = []
    def normalize(form, text):
        calls.append((form, text))
        return unicodedata.normalize(form, text)
    deps = SimpleNamespace(unicodedata=SimpleNamespace(normalize=normalize, combining=unicodedata.combining))
    words = [" École! ", "école!", "語", " 語 ", "STRASSE", "Straße"] * 1000
    assert owner._build_reference_indices(words, deps) == reference(words)
    assert len(calls) == 3


@pytest.mark.parametrize("near", [None, -1, 0, 1, 4, 5, 6, 7, 9, 10, 11, 12, 100])
def test_nearest_duplicate_preserves_first_on_ties(near):
    positions = [1, 7, 11]
    view = SimpleNamespace(word_exact_indices={"語": positions})
    expected = positions[0] if near is None else min(positions, key=lambda n: abs(n - near))
    assert owner._exact_reference_position(view, DEPS, " 語 ", near=near) == expected
    assert owner._exact_reference_position(view, DEPS, "", near=near) is None
    assert owner._exact_reference_position(view, DEPS, "missing", near=near) is None


def test_nearest_duplicate_uses_bounded_index_access():
    class Indexed(list):
        accesses = 0
        def __iter__(self):
            pytest.fail("nearest lookup must not scan all occurrences")
        def __getitem__(self, index):
            self.accesses += 1
            return super().__getitem__(index)
    positions = Indexed(range(0, 380000, 2))
    view = SimpleNamespace(word_exact_indices={"語": positions})
    assert owner._exact_reference_position(view, DEPS, "語", near=190001) == 190000
    assert positions.accesses <= 21
