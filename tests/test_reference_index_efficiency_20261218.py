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


def test_large_canonical_index_reuses_original_strings_and_preserves_mixed_values():
    # The fast path covers all three classes, not only a handful of words.
    allowed = "abcdefghijklmnopqrstuvwxyz0123456789" + "".join(
        chr(i) for i in range(0x4e00, 0xa000)
    )
    assert owner._CANONICAL_REFERENCE_WORD(allowed)
    assert allowed.strip().casefold() == allowed == unicodedata.normalize("NFKD", allowed)
    assert all(ch.isalnum() and not unicodedata.combining(ch) for ch in allowed)
    words = [f"字典詞{i:06d}" for i in range(20_000)]
    words.extend(["字典詞000000", " École!", "école!", "Straße", "STRASSE", " 啁𠯩 ", "語"])
    assert owner._reference_reuse_enabled(words, unicodedata)
    result = owner._build_reference_indices(words, DEPS)
    assert result == reference(words)
    keys, exact, positions, _, _ = result
    assert all(keys[i] is words[i] for i in range(20_000))
    assert keys[20_000] is words[0]
    assert positions["字典詞000000"] == [0, 20_000] and exact["字典詞000000"] == 0


def test_reference_cost_strategy_keeps_noncanonical_and_injected_normalizers_on_legacy_path():
    words = [f"école-{i:06d}" for i in range(20_000)]
    assert not owner._reference_reuse_enabled(words, unicodedata)
    assert owner._build_reference_indices(words, DEPS) == reference(words)
    injected = SimpleNamespace(normalize=unicodedata.normalize, combining=unicodedata.combining)
    canonical = ["字"] * 20_000
    assert not owner._reference_reuse_enabled(canonical, injected)
    assert owner._build_reference_indices(canonical, SimpleNamespace(unicodedata=injected)) == reference(canonical)

def test_reference_cost_sample_does_not_alias_periodic_mixed_list():
    # 20% accented words regularly spaced; a fixed stratum offset would
    # hit only those words for a 360,000-entry reference list.
    words = [f"école-{i:06d}" if i % 5 == 0 else f"字典詞{i:06d}" for i in range(360_000)]
    assert owner._reference_reuse_enabled(words, unicodedata)


def test_exact_reference_key_is_idempotent_for_every_unicode_scalar():
    # Raw dictionary hits are safe only because the existing exact-key
    # transformation is idempotent (including non-BMP and malformed
    # surrogate scalar values representable by a Python string).
    for value in range(0x110000):
        key = chr(value).strip().casefold()
        assert key.strip().casefold() == key


def test_reference_list_filter_preserves_comment_and_all_unicode_whitespace(monkeypatch, tmp_path):
    from picture_capture.models import read_noncomment_lines
    from picture_capture.text import encoding

    whitespace = [chr(i) for i in range(0x110000) if chr(i).isspace()]
    lines = [line for char in whitespace for line in (
        char + "'comment" + char, char + "字𠯩" + char,
        char + "’not-a-comment" + char, char * 3,
    )] + ["", "'comment", "詞'內", "字\n"]
    expected = [raw.strip() for raw in lines if raw.strip() and not raw.lstrip().startswith("'")]
    monkeypatch.setattr(encoding, "iter_text_lines_detected", lambda _: iter(lines))
    assert read_noncomment_lines(tmp_path / "unused") == expected


@pytest.mark.parametrize("unsorted", [False, True])
def test_large_sorted_order_probe_preserves_identity_and_stable_ties(unsorted):
    words = [f"字典詞{i // 2:06d}" for i in range(36000)]
    if unsorted:
        words[-1] = words[0]
    result = owner._build_reference_indices(words, DEPS)
    assert result == reference(words)
    keys, _, _, sorted_keys, order = result
    assert (keys is sorted_keys) == (not unsorted)
    if not unsorted:
        assert order == list(range(len(words)))


def test_canonical_fast_index_keeps_casefold_collisions_and_first_occurrence():
    words = [" 字典詞000000 ", "字典詞000000", "WORD", "word"] + [
        f"字典詞{i:06d}" for i in range(1, 36001)]
    assert owner._reference_reuse_enabled(words, unicodedata)
    result = owner._build_reference_indices(words, DEPS)
    assert result == reference(words)
    assert result[2]["字典詞000000"] == [0, 1]
    assert result[2]["word"] == [2, 3]


@pytest.mark.parametrize("kind", ["sorted", "duplicate", "unsorted", "mixed"])
def test_bulk_sorted_index_requires_full_proof_and_preserves_general_fallback(kind, monkeypatch):
    words = [f"字典詞{i:06d}" for i in range(36000)]
    if kind == "duplicate":
        words[-1] = words[-2]
    elif kind == "unsorted":
        words[8192], words[8191] = words[8191], words[8192]
    elif kind == "mixed":
        words[-1] = "字典詞É"
    native = owner._reuse_reference_spellings
    calls = []
    def observe(*args):
        calls.append(True)
        return native(*args)
    monkeypatch.setattr(owner, "_reuse_reference_spellings", observe)
    result = owner._build_reference_indices(words, DEPS)
    assert result == reference(words)
    assert calls == ([] if kind == "sorted" else [True])
    if kind == "sorted":
        assert result[0] is result[3]
        assert result[0] is not words and all(a is b for a, b in zip(result[0], words))


@pytest.mark.parametrize("stop_at", [1, 3, 7, 12, 17])
def test_bulk_reference_cancellation_during_proof_build_or_publication(stop_at):
    words = [f"字典詞{i:06d}" for i in range(36000)]
    calls = []
    def cancelled():
        calls.append(True)
        return len(calls) >= stop_at
    assert owner._bulk_sorted_reference(words, cancelled) is None
    assert len(calls) == stop_at


def test_bulk_index_does_not_bypass_list_subclass_iteration(monkeypatch):
    class Words(list):
        def __iter__(self):
            yield from reversed(self[:])
    words = Words(f"字典詞{i:06d}" for i in range(36000))
    monkeypatch.setattr(owner, "_bulk_sorted_reference",
                        lambda *args: pytest.fail("bulk must not bypass custom iteration"))
    assert owner._build_reference_indices(words, DEPS) == reference(words)


def test_late_bulk_rejection_never_builds_index_ranges(monkeypatch):
    words = [f"字典詞{i:06d}" for i in range(36000)]
    words[-1] = words[-2]
    import builtins
    ranges = []
    def observed_range(*args):
        ranges.append(args)
        return builtins.range(*args)
    monkeypatch.setattr(owner, "range", observed_range, raising=False)
    assert owner._bulk_sorted_reference(words, None) is owner._BULK_REFERENCE_INELIGIBLE
    assert ranges == [(0, len(words), 8192)]


def test_bulk_reference_order_shares_immutable_indices_without_changing_values():
    words = [f"字典詞{i:06d}" for i in range(36000)]
    keys, exact, positions, sorted_keys, order = owner._bulk_sorted_reference(words, None)
    assert keys is sorted_keys and keys == words
    assert order == list(range(len(words)))
    for index in (0, 256, 257, 8191, 8192, len(words) - 1):
        assert order[index] is exact[words[index]]
        assert order[index] is positions[words[index]][0]



@pytest.mark.parametrize("kind", ["sorted", "duplicate", "unsorted", "mixed"])
def test_compact_reference_indices_preserve_every_key_occurrence_and_order(kind):
    words = [f"字典詞{i:06d}" for i in range(36000)]
    if kind == "duplicate":
        words[-1] = words[-2]
    elif kind == "unsorted":
        words[8191], words[8192] = words[8192], words[8191]
    elif kind == "mixed":
        words[-1] = " École!"
    expected = reference(words)
    result = owner._build_reference_indices(words, DEPS, compact=True)
    keys, exact, positions, sorted_keys, order = result
    assert (list(keys), dict(exact), dict(positions), list(sorted_keys), list(order)) == expected
    if kind == "sorted":
        assert isinstance(keys, tuple) and keys is sorted_keys
        assert isinstance(order, range)
        assert not isinstance(exact, dict) and not isinstance(positions, dict)
        assert positions.get("missing", []) == []
        assert exact.get("missing") is None
        for i in (0, 8192, 17999, len(words)-1):
            assert owner._exact_reference_position(
                SimpleNamespace(word_exact_indices=positions), DEPS, words[i], near=99999,
            ) == i
        # The derived snapshot neither aliases mutable input nor exposes a
        # mutable occurrence list shared across subsequent lookups.
        key = words[0]
        words[0] = "changed"
        positions[key].append(999)
        assert keys[0] == key and positions[key] == [0]
        with pytest.raises(TypeError):
            exact[key] = 99
    else:
        assert isinstance(exact, dict) and isinstance(positions, dict)


def test_compact_reference_cancellation_cannot_publish_even_after_proof():
    words = [f"字典詞{i:06d}" for i in range(36000)]
    checks = []
    def cancelled():
        checks.append(1)
        return len(checks) >= 6
    assert owner._bulk_sorted_reference(words, cancelled, compact=True) is None
    assert len(checks) == 6


def test_extended_cjk_identity_folding_is_exhaustive_for_supported_unicode():
    # No compatibility ideographs, surrogate codepoints or unassigned holes
    # can enter the compact path. Verify the actual Python UCD, not a sample.
    ranges = ((0x3400, 0x4dbf), (0x20000, 0x2a6df),
              (0x2a700, 0x2b73f), (0x2b740, 0x2b81f),
              (0x2b820, 0x2ceaf), (0x2ceb0, 0x2ebef),
              (0x2ebf0, 0x2ee5f), (0x30000, 0x3134f),
              (0x31350, 0x323af))
    for low, high in ranges:
        for codepoint in range(low, high + 1):
            ch = chr(codepoint)
            accepted = owner._CANONICAL_REFERENCE_WORD(ch)
            assert accepted == ch.isalnum()
            if accepted:
                assert ch.strip().casefold() == ch == unicodedata.normalize("NFKD", ch)
                assert not unicodedata.combining(ch)
    for ch in ("豈", "\U0002f800", "\ufe00", "\U000e0100", "\u0301", "\ud800",
               "Ａ", "１", "É", "ß", "\u3000", "𠯩\U000e0100", "啁 𠯩"):
        assert not owner._CANONICAL_REFERENCE_WORD(ch)


@pytest.mark.parametrize("prefix", ["啁𠯩", "㐀詞", "\U00030000字"])
def test_sorted_rare_cjk_compact_index_preserves_every_character_and_position(prefix):
    words = [f"{prefix}{i:06}" for i in range(36000)]
    expected = reference(words)
    assert owner._reference_reuse_enabled(words, unicodedata)
    keys, exact, positions, sorted_keys, order = owner._build_reference_indices(words, DEPS, compact=True)
    assert isinstance(keys, tuple) and keys is sorted_keys
    assert isinstance(order, range)
    assert (list(keys), dict(exact), dict(positions), list(sorted_keys), list(order)) == expected
    assert all(a is b for a, b in zip(keys, words))
    for index in (0, 8191, 8192, len(words)-1):
        assert exact[words[index]] == index
        assert positions[words[index]] == [index]
    words[0] = "changed"
    assert keys[0] == prefix + "000000"


@pytest.mark.parametrize("fault", ["duplicate", "unsorted", "variation", "compatibility", "unassigned"])
def test_rare_cjk_falls_back_without_discarding_unicode_or_duplicate_identity(fault):
    words = [f"啁𠯩{i:06}" for i in range(36000)]
    if fault == "duplicate":
        words[-1] = words[-2]
    elif fault == "unsorted":
        words[8191], words[8192] = words[8192], words[8191]
    else:
        words[-1] += {"variation": "\U000e0100", "compatibility": "\U0002f800",
                      "unassigned": "\U0002a6e0"}[fault]
    expected = reference(words)
    assert owner._bulk_sorted_reference(words, None, compact=True) is owner._BULK_REFERENCE_INELIGIBLE
    assert owner._build_reference_indices(words, DEPS, compact=True) == expected
