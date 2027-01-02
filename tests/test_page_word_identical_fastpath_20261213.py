"""Unchanged pages bypass sequence alignment, changed pages retain it."""
import pytest

from picture_capture.proofreading import page_word_mapping as owner


@pytest.mark.parametrize("words", [
    [], ["甲"], ["甲"] * 3000, ["a", "", "é", "e\u0301", "a#"],
])
def test_unchanged_page_skips_sequence_matcher(monkeypatch, words):
    def forbidden(*args, **kwargs):
        pytest.fail("unchanged exact text page must not run sequence alignment")

    monkeypatch.setattr(owner.difflib, "SequenceMatcher", forbidden)
    assert owner._compare_page_word_sequences("0001", words, list(words)) == []
    assert owner._compare_page_word_mappings(
        ["0001"], {"0001": words}, {"0001": list(words)},
    ) == ([], {"新增": 0, "删除": 0, "修改": 0,
               "old_rows": len(words), "new_rows": len(words)})


def test_changed_page_still_aligns_exact_duplicates(monkeypatch):
    real = owner.difflib.SequenceMatcher
    calls = []

    def observed(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(owner.difflib, "SequenceMatcher", observed)
    changes = owner._compare_page_word_sequences(
        "0001", ["甲", "甲", "乙"], ["甲", "甲", "插入", "乙"],
    )
    assert calls == [{"a": ["甲", "甲", "乙"],
                      "b": ["甲", "甲", "插入", "乙"], "autojunk": False}]
    assert changes == [{"kind": "新增", "page": "0001",
                        "old_index": None, "old": "",
                        "new_index": 3, "new": "插入"}]


def test_nonordinary_values_retain_original_validation():
    # The old matcher rejects unhashable elements; the identical-text fast
    # path must not silently reinterpret unsupported values as equal text.
    with pytest.raises(TypeError):
        owner._compare_page_word_sequences("0001", [["a"]], [["a"]])
