import tkinter as tk
import unicodedata
from pathlib import Path
from types import SimpleNamespace

from picture_capture.ui import review_reference_workflow as owner


class Var:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def test_large_index_schedules_without_blocking_or_publishing_stale_source():
    jobs = []
    displays = []
    words = ["résumé", "語", "resume", "語"] * 5000
    project = SimpleNamespace(root=Path("."), words=words)
    app = SimpleNamespace(
        settings=SimpleNamespace(wordslist_path="wordslist.txt"),
        project=project,
        _start_ui_worker=lambda key, work, done, fail: jobs.append((key, work, done, fail)) or len(jobs),
    )
    review = SimpleNamespace(
        parent=app, word_window_var=Var(), vars=[Var("語")], active_index=0,
        _clear_word_list_rows=lambda: None, winfo_exists=lambda: True,
        locate_reference_word=displays.append,
    )
    deps = SimpleNamespace(
        tk=tk, unicodedata=unicodedata,
        resolve_wordslist_path=lambda root, path: root / path,
    )
    owner.refresh_wordslist_display(review, deps)
    assert len(jobs) == 1 and not displays and review._reference_index_pending
    assert "正在准备" in review.word_window_var.get()
    owner.refresh_wordslist_display(review, deps)
    assert len(jobs) == 1   # same file and pending callback do not start duplicate work
    owner.locate_reference_word(review, deps, "語")  # no empty/stale-index jump
    project.words = ["new"] * 20000
    owner.refresh_wordslist_display(review, deps)
    _, first, old_done, _ = jobs[0]
    _, second, current_done, _ = jobs[1]
    old_result = first()
    assert old_result is None  # superseded work must stop, not just discard publication
    old_done(old_result)
    assert review.word_exact_index == {} and review._reference_index_pending
    review.vars[0].set("new")
    current_done(second())
    assert review.word_exact_index == {"new": 0}
    assert review.word_exact_indices["new"] == list(range(20000))
    assert displays == ["new"]
    owner.refresh_wordslist_display(review, deps)
    assert len(jobs) == 2  # changing locator mode need not rebuild the same list


def test_folded_sort_keeps_duplicate_tie_order_and_original_list():
    words = ["語", "É", "A", "é", "語", "á"]
    keys, exact, occurrences, ordered_keys, ordered_indices = owner._build_reference_indices(
        words, SimpleNamespace(unicodedata=unicodedata),
    )
    assert keys == ["語", "e", "a", "e", "語", "a"]
    assert ordered_indices == [2, 5, 1, 3, 0, 4]
    assert ordered_keys == [keys[i] for i in ordered_indices]
    assert exact["語"] == 0 and occurrences["語"] == [0, 4]
    assert len(words) == 6


def test_reference_fast_key_matches_legacy_normalization_for_supported_and_other_scripts():
    def old_key(word):
        text = unicodedata.normalize("NFKD", word.casefold().strip())
        return "".join(ch for ch in text if not unicodedata.combining(ch) and ch.isalnum())

    common_cjk = "".join(chr(value) for value in range(0x4E00, 0xA000))
    samples = (
        common_cjk, " 字典詞000000詞 ", " ABC123 ", "臺Ｗｏｒｄ０９",
        "  Á-b.or ", "Straße", "啁𠯩", "Γειά", "مرحَبًا", "がな",
        "한글", "ऋषि", "k\u0301_文", "_ · ", "",
    )
    deps = SimpleNamespace(unicodedata=unicodedata)
    assert all(owner._wordslist_lookup_key(deps, word) == old_key(word) for word in samples)

def test_reference_worker_cancellation_before_and_during_indexing():
    class CountingWords(list):
        consumed = 0

        def __iter__(self):
            for word in super().__iter__():
                self.consumed += 1
                yield word

    deps = SimpleNamespace(unicodedata=unicodedata)
    words = CountingWords(f"字典詞{i:06d}" for i in range(100_000))
    assert owner._build_reference_indices(words, deps, cancelled=lambda: True) is None
    assert words.consumed == 0
    checks = 0

    def cancel_after_chunk():
        nonlocal checks
        checks += 1
        return checks >= 3

    assert owner._build_reference_indices(words, deps, cancelled=cancel_after_chunk) is None
    assert 0 < words.consumed <= 1025
