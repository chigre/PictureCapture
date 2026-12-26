import tkinter as tk
import unicodedata
import pytest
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


@pytest.mark.parametrize("crop_failure", [False, True])
def test_initial_review_layout_dispatches_interactive_crop_before_reference_index(crop_failure):
    """The reference worker cannot delay the first editor's crop dispatch."""
    from picture_capture.ui import review_layout_events as layout
    import tkinter as tk

    events = []

    def start_crop(**kwargs):
        events.append(("crop", kwargs))
        if crop_failure:
            raise RuntimeError("synthetic crop dispatch failure")

    view = SimpleNamespace(
        winfo_exists=lambda: True, _fit_review_left_pane_to_toolbar=lambda: events.append("geometry"),
        update_idletasks=lambda: None, _review_auto_zoom_job=None,
        _review_image_area_width=lambda: 650, _request_render_rows=start_crop,
        refresh_wordslist_display=lambda: events.append("reference"),
    )
    if crop_failure:
        with pytest.raises(RuntimeError, match="synthetic crop dispatch failure"):
            layout._initialize_review_layout_and_rows(view, deps={"tk": tk})
    else:
        layout._initialize_review_layout_and_rows(view, deps={"tk": tk})
    assert view._review_auto_zoom_width == 650
    assert events == ["geometry", ("crop", {"focus_index": 0}), "reference"]


def test_destroyed_review_never_starts_initial_crop_or_reference_work():
    from picture_capture.ui import review_layout_events as layout
    import tkinter as tk

    view = SimpleNamespace(winfo_exists=lambda: False)
    layout._initialize_review_layout_and_rows(view, deps={"tk": tk})


def test_review_destroyed_during_initial_crop_dispatch_does_not_start_reference():
    from picture_capture.ui import review_layout_events as layout

    live = True

    def destroy_during_dispatch(**_kwargs):
        nonlocal live
        live = False

    view = SimpleNamespace(
        winfo_exists=lambda: live, _fit_review_left_pane_to_toolbar=lambda: None,
        update_idletasks=lambda: None, _review_auto_zoom_job=None,
        _review_image_area_width=lambda: 650, _request_render_rows=destroy_during_dispatch,
        refresh_wordslist_display=lambda: pytest.fail("destroyed view started reference work"),
    )
    layout._initialize_review_layout_and_rows(view, deps={"tk": tk})


def test_live_review_keeps_reference_available_when_initial_geometry_fails():
    from picture_capture.ui import review_layout_events as layout

    reference = []

    def fail_layout():
        raise tk.TclError("temporary geometry failure")

    view = SimpleNamespace(
        winfo_exists=lambda: True, _fit_review_left_pane_to_toolbar=lambda: None,
        update_idletasks=fail_layout,
        _request_render_rows=lambda **_kw: pytest.fail("uncalculated geometry was dispatched"),
        refresh_wordslist_display=lambda: reference.append(True),
    )
    layout._initialize_review_layout_and_rows(view, deps={"tk": tk})
    assert reference == [True]


def test_retiring_completed_reference_releases_view_owned_derived_data_only():
    """A closed view retained by prefetch must not retain the entire index."""
    words = ["語", "字"]
    keys = list(words)
    positions = {"語": [0], "字": [1]}
    old_token = object()
    review = SimpleNamespace(
        parent=SimpleNamespace(project=SimpleNamespace(words=words)),
        _reference_index_cancel=None, _reference_index_pending=False,
        _reference_index_token=old_token, _reference_index_words=words,
        word_keys=keys, sorted_word_keys=keys, word_exact_index={"語": 0, "字": 1},
        word_exact_indices=positions, sorted_word_indices=[0, 1],
        word_sort_key_cache={0: ("字", "字")}, _previous_reference_base_cache=(5, 1),
    )
    owner.retire_reference_index(review)
    assert review._reference_index_token is not old_token
    assert review._reference_index_words is None and review._previous_reference_base_cache is None
    assert not review.word_keys and not review.sorted_word_keys and not review.word_exact_indices
    assert not review.word_exact_index and not review.sorted_word_indices and not review.word_sort_key_cache
    assert keys == words == ["語", "字"] and positions == {"語": [0], "字": [1]}
    assert review.parent.project.words is words
    owner.retire_reference_index(review)  # native destruction may repeat retirement
    assert not review.word_keys and review.parent.project.words is words


def test_replacing_reference_invalidates_previous_page_anchor_even_on_same_page():
    project = SimpleNamespace(root=Path("."), words=["new", "語"])
    review = SimpleNamespace(
        parent=SimpleNamespace(project=project, settings=SimpleNamespace(wordslist_path="words.txt")),
        word_window_var=Var(), vars=[Var("語")], active_index=0,
        _clear_word_list_rows=lambda: None, locate_reference_word=lambda _: None,
        _reference_index_words=["old"], _previous_reference_base_cache=(5, 150),
    )
    deps = SimpleNamespace(tk=tk, unicodedata=unicodedata, resolve_wordslist_path=lambda root, path: root / path)
    owner.refresh_wordslist_display(review, deps)
    assert review.word_exact_index == {"new": 0, "語": 1}
    assert review._previous_reference_base_cache is None


def test_retired_view_ignores_late_reference_focus_and_reload_callbacks():
    """Native focus/close callbacks must not repopulate a released index."""
    view = SimpleNamespace(
        _prefetch_closed=True, _reference_index_pending=False,
        parent=SimpleNamespace(project=SimpleNamespace(words=["語"])),
        active_index=0,
        _infer_reference_target=lambda *_: pytest.fail("closed view tried to infer reference position"),
        _clear_word_list_rows=lambda: pytest.fail("closed view tried to reinitialize reference"),
    )
    owner.locate_reference_word(view, SimpleNamespace(), "語")
    owner.refresh_wordslist_display(view, SimpleNamespace())



def test_live_sorted_reference_worker_publishes_compact_index():
    jobs, displays = [], []
    words = [f"字典詞{i:06d}" for i in range(36000)]
    project = SimpleNamespace(root=Path("."), words=words)
    app = SimpleNamespace(
        settings=SimpleNamespace(wordslist_path="wordslist.txt"),
        project=project,
        _start_ui_worker=lambda key, work, done, fail: jobs.append((work, done)) or 1,
    )
    view = SimpleNamespace(parent=app, word_window_var=Var(), vars=[Var(words[123])],
        active_index=0, _clear_word_list_rows=lambda: None, winfo_exists=lambda: True,
        locate_reference_word=displays.append)
    deps = SimpleNamespace(tk=tk, unicodedata=unicodedata,
        resolve_wordslist_path=lambda root, path: root / path)
    owner.refresh_wordslist_display(view, deps)
    work, done = jobs[0]
    done(work())
    assert not view._reference_index_pending
    assert isinstance(view.sorted_word_indices, range)
    assert owner._exact_reference_position(view, deps, words[123]) == 123
    assert displays == [words[123]]
    owner.retire_reference_index(view)
    assert not view.word_exact_indices and project.words is words
