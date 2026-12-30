"""ReviewWindow reference-list lookup and virtualized browsing.

ReviewWindow delegates without importing the heavyweight GUI shell.
"""
from __future__ import annotations

import re
from threading import Event
import unicodedata as _stdlib_unicodedata
from bisect import bisect_left
from dataclasses import dataclass
from itertools import islice
from operator import le, lt
from typing import TYPE_CHECKING
from .review_initial_priority import wait_initial_crop_priority

if TYPE_CHECKING:
    import tkinter as tk
    from pathlib import Path


@dataclass(frozen=True)
class ReviewReferenceDeps:
    """Live legacy collaborators captured separately for each callback."""
    tk: object
    filedialog: object
    messagebox: object
    Path: object
    unicodedata: object
    bisect: object
    resolve_wordslist_path: object
    read_pdic: object
    pdic_path: object
    reference_sort_key: object
    _is_cjk_review_index: object


def _effective_wordslist_locator_mode(self, deps: ReviewReferenceDeps) -> str:
    _is_cjk_review_index = deps._is_cjk_review_index
    """Resolve the auxiliary-list locator without assuming page alignment.

    Chinese projects default to a sorted external-index workflow because a
    one-word-per-line index copied from another dictionary can contain many
    missing/extra entries. Latin projects keep the historical sequential
    behaviour unless the user explicitly selects the external-index mode.
    """
    settings = getattr(self.parent, "settings", None)
    mode = str(getattr(settings, "wordslist_locator_mode", "auto") or "auto").lower()
    if mode in {"sorted", "sequential"}:
        return mode
    if settings is not None and _is_cjk_review_index(settings):
        return "sorted"
    return "sequential"


def _change_wordslist_locator_mode(self, deps: ReviewReferenceDeps, _event: tk.Event | None = None) -> None:
    key = self.WORDSLIST_LOCATOR_LABEL_TO_KEY.get(self.wordslist_locator_var.get(), "auto")
    self.parent.settings.wordslist_locator_mode = key
    self.parent.save_settings()
    self._previous_reference_base_cache = None
    self.refresh_wordslist_display()


_UNFILTERED_LOOKUP_KEY = re.compile(r"[a-zA-Z0-9\u4e00-\u9fff]+").fullmatch
_BASIC_CANONICAL_REFERENCE_WORD = re.compile(r"[a-z0-9\u4e00-\u9fff]+").fullmatch
# Unified ideographs, not compatibility ideographs (which can decompose).
# The assigned-character check rejects reserved holes inside these blocks.
_EXTENDED_CANONICAL_REFERENCE_WORD = re.compile(
    r"[a-z0-9\u3400-\u4dbf\u4e00-\u9fff"
    r"\U00020000-\U0002a6df\U0002a700-\U0002b73f\U0002b740-\U0002b81f"
    r"\U0002b820-\U0002ceaf\U0002ceb0-\U0002ebef\U0002ebf0-\U0002ee5f"
    r"\U00030000-\U0003134f\U00031350-\U000323af]+"
).fullmatch


def _CANONICAL_REFERENCE_WORD(word):
    """Identity folding for lowercase ASCII and assigned unified ideographs."""
    return bool(_BASIC_CANONICAL_REFERENCE_WORD(word)) or (
        str.isalnum(word) and bool(_EXTENDED_CANONICAL_REFERENCE_WORD(word))
    )


def _reference_reuse_enabled(words, unicode_module) -> bool:
    # A bounded, distributed sample avoids adding a regex to every entry
    # of dictionaries dominated by other scripts or compatibility forms.
    # Only the real standard-library normalizer has the proven invariant.
    if (unicode_module is not _stdlib_unicodedata
            or not isinstance(words, (list, tuple)) or len(words) < 20_000):
        return False
    # Vary the small offset within each stratum: a periodic list must not
    # alias every sample to the same position in its repeating pattern.
    return sum(bool(_CANONICAL_REFERENCE_WORD(words[i * len(words) // 64 + i]))
               for i in range(64)) >= 48


def _wordslist_lookup_key(deps: ReviewReferenceDeps, word: str) -> str:
    """Cheap lookup key for the auxiliary list, not for dictionary order validation.

    Full collation_key() intentionally supports custom alphabets and multi-letter
    collation units, but compiling that machinery 190k times is unnecessary for
    merely positioning the review helper near an OCR word. Exact spelling lookup
    is attempted first; this folded key is only the fallback.
    """
    return _fold_reference_key(deps.unicodedata, (word or "").casefold().strip())


def _fold_reference_key(unicodedata, key: str) -> str:
    text = unicodedata.normalize("NFKD", key)
    # These ASCII and CJK characters are all alphanumeric with combining
    # class zero. Keep the general filter for every other script and symbol.
    if _UNFILTERED_LOOKUP_KEY(text):
        return text
    return "".join(ch for ch in text if not unicodedata.combining(ch) and ch.isalnum())


_BULK_REFERENCE_INELIGIBLE = object()


def _canonical_reference_block(block):
    """Prove canonical words in bounded bulk, including rare CJK characters."""
    # A nonempty concatenation of canonical words remains canonical, and a
    # canonical concatenation of nonempty words proves each constituent.
    # This includes supplementary-plane ideographs, not compatibility forms.
    if block and isinstance(block[0], str):
        try:
            lengths = list(map(str.__len__, block))
            if min(lengths) > 0 and sum(lengths) <= 262_144:
                joined = "".join(block)
                if joined.isascii():
                    if joined.isalnum() and joined == joined.lower():
                        return True
                elif joined.isalnum() and _EXTENDED_CANONICAL_REFERENCE_WORD(joined):
                    return True
        except (TypeError, MemoryError):
            # Alternate input types and resource pressure retain the old proof.
            pass
    return all(map(_CANONICAL_REFERENCE_WORD, block))


def _bulk_sorted_reference(reference_words, cancelled, *, compact=False):
    """Build a proven strictly sorted canonical list without per-word dict probes.

    Reject duplicates, other scripts/normalization and out-of-order words
    rather than assuming the sample proves the full dictionary. Work in
    bounded blocks so a retired source can stop during either pass.
    """
    # Prove eligibility before allocating either large dictionary. An
    # unsorted or mixed dictionary may fail at its very last word.
    previous = None
    for start in range(0, len(reference_words), 8192):
        if cancelled is not None and cancelled():
            return None
        block = reference_words[start:start + 8192]
        if (not _canonical_reference_block(block)
                or (previous is not None and previous >= block[0])
                or not all(map(lt, block, islice(block, 1, None)))):
            return _BULK_REFERENCE_INELIGIBLE
        previous = block[-1]
    if compact:
        # The full proof guarantees identity folding, uniqueness and strict
        # ordering. A private immutable snapshot is a complete index here;
        # no duplicate dict/list/range allocations are necessary.
        from ..lexicon.sorted_reference import compact_sorted_indices
        result = compact_sorted_indices(reference_words)
        return None if cancelled is not None and cancelled() else result
    exact, positions = {}, {}
    for start in range(0, len(reference_words), 8192):
        if cancelled is not None and cancelled():
            return None
        block = reference_words[start:start + 8192]
        exact.update(zip(block, range(start, start + len(block))))
    items = iter(exact.items())
    while True:
        if cancelled is not None and cancelled():
            return None
        block = {key: [index] for key, index in islice(items, 8192)}
        if not block:
            break
        positions.update(block)
    keys = list(reference_words)
    # Strictly increasing unique keys were proved above. The insertion
    # order of exact is therefore precisely the original page order.
    # Reuse its integer objects rather than allocate another full range;
    # positions already share those same immutable integer values.
    order = list(exact.values())
    if cancelled is not None and cancelled():
        return None
    return keys, exact, positions, keys, order


def _reuse_reference_spellings(reference_words, unicodedata, cancelled=None):
    """Index canonical spellings without retaining identical string copies."""
    keys, exact, positions = [], {}, {}
    for i, word in enumerate(reference_words):
        if cancelled is not None and (i & 1023) == 0 and cancelled():
            return None
        # Stored exact keys are stripped/casefolded and idempotent.
        # An exact raw hit can reuse the earlier folded key directly.
        occurrences = positions.get(word)
        if occurrences is not None:
            keys.append(keys[occurrences[0]])
            occurrences.append(i)
            continue
        canonical = bool(_CANONICAL_REFERENCE_WORD(word))
        # These lowercase ASCII/digit/unified CJK strings have no whitespace
        # or decompositions. Keep the original immutable string instead of
        # allocating another full dictionary of identical spellings.
        if canonical:
            # The raw lookup above already proved this exact key is absent.
            # Canonical text is its own folded key, so avoid another lookup.
            exact[word] = i
            positions[word] = [i]
            keys.append(word)
            continue
        key = word.strip().casefold()
        occurrences = positions.get(key)
        if occurrences is None:
            exact[key] = i
            positions[key] = [i]
            keys.append(_fold_reference_key(unicodedata, key))
        else:
            keys.append(keys[occurrences[0]])
            occurrences.append(i)
    return keys, exact, positions


def _build_reference_indices(reference_words, deps: ReviewReferenceDeps, *, cancelled=None, compact=False):
    """Pure indexing work; terminate retired sources without touching Tk."""
    if cancelled is not None and cancelled():
        return None
    unicodedata = deps.unicodedata
    if _reference_reuse_enabled(reference_words, unicodedata):
        # The common canonical, strictly sorted dictionary needs neither
        # duplicate lookup nor a subsequent sorting pass. A full proof is
        # mandatory; any failed block uses the established general owner.
        # List subclasses may provide custom iteration/consumption semantics.
        # Slicing in bulk would bypass them, including their cancel boundaries.
        if type(reference_words) in (list, tuple):
            bulk = (_bulk_sorted_reference(reference_words, cancelled, compact=True)
                    if compact else _bulk_sorted_reference(reference_words, cancelled))
            if bulk is not _BULK_REFERENCE_INELIGIBLE:
                return bulk
        result = _reuse_reference_spellings(reference_words, unicodedata, cancelled)
        if result is None:
            return None
        keys, exact, positions = result
    else:
        # Preserve the ordinary path exactly for other scripts, small
        # dictionaries and injected normalizers; no extra spelling probe.
        keys, exact, positions = [], {}, {}
        for i, word in enumerate(reference_words):
            if cancelled is not None and (i & 1023) == 0 and cancelled():
                return None
            key = word.strip().casefold()
            occurrences = positions.get(key)
            if occurrences is None:
                exact[key] = i
                positions[key] = [i]
                # casefold neither introduces nor removes surrounding whitespace.
                keys.append(_fold_reference_key(unicodedata, key))
            else:
                keys.append(keys[occurrences[0]])
                occurrences.append(i)
    if cancelled is not None and cancelled():
        return None
    # Keep the lightweight folded order. Chinese pinyin stays on-demand.
    # C-level iterator advancement avoids indexing twice and running a
    # Python generator frame per word in the already-sorted common case.
    # Identical comparisons and early exit; ties retain the original order.
    if keys and all(map(le, keys, islice(keys, 1, None))):
        sorted_keys = keys
        sorted_positions = list(range(len(keys)))
    else:
        sorted_positions = sorted(range(len(keys)), key=keys.__getitem__)
        sorted_keys = [keys[i] for i in sorted_positions]
    if cancelled is not None and cancelled():
        return None
    return keys, exact, positions, sorted_keys, sorted_positions


def retire_reference_index(view):
    """Retire the view's derived index without changing the project's words."""
    event = getattr(view, "_reference_index_cancel", None)
    if event is not None:
        event.set()
    view._reference_index_cancel = None
    view._reference_index_token = object()
    view._reference_index_pending = False
    view._reference_pending_words = None
    view._reference_index_words = None
    # A closed window may remain reachable from an in-flight neighbor worker.
    # Drop index references now rather than retaining an entire dictionary
    # until that worker returns. Replace containers, never clear an aliased
    # list/dictionary or mutate the shared ProjectState.words source.
    view.word_keys, view.word_exact_index, view.word_exact_indices = [], {}, {}
    view.sorted_word_keys, view.sorted_word_indices = [], []
    view.word_sort_key_cache = {}
    view._previous_reference_base_cache = None


def refresh_wordslist_display(self, deps: ReviewReferenceDeps) -> None:
    # Native destruction/close can leave queued focus or reload callbacks.
    # A retired view cannot reacquire the reference source or launch work.
    if getattr(self, "_prefetch_closed", False):
        return
    project = self.parent.project
    words = project.words if project else []
    if (getattr(self, "_reference_index_pending", False)
            and getattr(self, "_reference_pending_words", None) is words):
        return
    self._clear_word_list_rows()
    self.word_highlight_index = None
    self.word_window_start = 0
    self.word_window_indices = []
    path_name = deps.resolve_wordslist_path(project.root, self.parent.settings.wordslist_path).name if project else "未选择"
    self.word_window_var.set(f"{path_name} | 0-0 / {len(words)}")

    def reveal_current():
        if words:
            if self.vars and 0 <= self.active_index < len(self.vars):
                self.locate_reference_word(self.vars[self.active_index].get())
            else:
                self._show_wordslist_window(0)

    if getattr(self, "_reference_index_words", None) is words:
        reveal_current()
        return

    retire_reference_index(self)
    token = self._reference_index_token

    def still_current():
        if self._reference_index_token is not token or self.parent.project is not project:
            return False
        if project is not None and project.words is not words:
            return False
        return True

    def apply(indices):
        if indices is None or not still_current():
            return
        self._reference_index_cancel = None
        self._reference_index_pending = False
        self._reference_pending_words = None
        (
            self.word_keys, self.word_exact_index, self.word_exact_indices,
            self.sorted_word_keys, self.sorted_word_indices,
        ) = indices
        self._reference_index_words = words
        self.word_window_var.set(f"{path_name} | 0-0 / {len(words)}")
        reveal_current()

    worker = getattr(self.parent, "_start_ui_worker", None)
    if len(words) >= 20_000 and callable(worker):
        cancel = self._reference_index_cancel = Event()
        self._reference_index_pending = True
        self._reference_pending_words = words
        self.word_window_var.set(f"{path_name} | 正在准备参考索引… {len(words)} 条")

        def done(indices):
            if self.winfo_exists():
                apply(indices)

        def failed(_error, _detail):
            if self.winfo_exists() and still_current():
                cancel.set()
                self._reference_index_cancel = None
                self._reference_index_pending = False
                self._reference_pending_words = None
                self.word_window_var.set(f"{path_name} | 参考索引未能建立；不影响校对")

        gate = getattr(self, "_initial_crop_priority", None)

        def build():
            wait_initial_crop_priority(gate, cancel.is_set)
            return _build_reference_indices(words, deps, cancelled=cancel.is_set, compact=True)

        try:
            generation = worker(f"review-reference-index-{id(self)}", build, done, failed)
        except (OSError, RuntimeError, deps.tk.TclError) as exc:
            failed(exc, None)
        else:
            if isinstance(generation, int) and generation < 0:
                failed(None, None)
        return
    apply(_build_reference_indices(words, deps))


def _show_wordslist_window(self, deps: ReviewReferenceDeps, target: int) -> None:
    resolve_wordslist_path = deps.resolve_wordslist_path
    """Render only a small window around one global wordslist index."""
    words = self.parent.project.words if self.parent.project else []
    if not words:
        self._clear_word_list_rows()
        self.word_window_indices = []
        self.word_window_start = 0
        self.word_highlight_index = None
        if hasattr(self, "word_window_var"):
            if self.parent.project:
                path = resolve_wordslist_path(
                    self.parent.project.root, self.parent.settings.wordslist_path
                )
                self.word_window_var.set(f"{path.name} | 0-0 / 0")
            else:
                self.word_window_var.set("未选择 | 0-0 / 0")
        return
    target = max(0, min(int(target), len(words) - 1))
    span = self.word_window_radius * 2 + 1
    start = max(0, target - self.word_window_radius)
    start = min(start, max(0, len(words) - span))
    end = min(len(words), start + span)
    self.word_window_start = start
    self.word_window_indices = list(range(start, end))
    if hasattr(self, "word_window_var"):
        path = resolve_wordslist_path(
            self.parent.project.root, self.parent.settings.wordslist_path
        )
        self.word_window_var.set(
            f"{path.name} | {start + 1}-{end} / {len(words)}"
        )
    self._render_word_list_rows(words)
    local = target - start
    self.word_highlight_index = local
    self._set_word_list_highlight(local)


def shift_wordslist_window(self, deps: ReviewReferenceDeps, direction: int) -> None:
    """Browse the large reference list by 100 rows without bulk rendering."""
    words = self.parent.project.words if self.parent.project else []
    if not words:
        return
    span = self.word_window_radius * 2 + 1
    step = 100
    start = max(
        0,
        min(
            self.word_window_start + int(direction) * step,
            max(0, len(words) - span),
        ),
    )
    target = min(
        len(words) - 1,
        start + min(self.word_window_radius, max(0, len(words) - 1 - start)),
    )
    self._show_wordslist_window(target)


def choose_wordslist_file(self, deps: ReviewReferenceDeps) -> None:
    tk = deps.tk
    filedialog = deps.filedialog
    messagebox = deps.messagebox
    Path = deps.Path
    resolve_wordslist_path = deps.resolve_wordslist_path
    if not self.parent.project:
        return
    current = resolve_wordslist_path(self.parent.project.root, self.parent.settings.wordslist_path)
    chosen = filedialog.askopenfilename(
        parent=self, title="选择 wordslist 参考词表",
        initialdir=str(current.parent if current.parent.exists() else self.parent.project.root),
        initialfile=current.name if current.name else "wordslist.txt",
        filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
    )
    if not chosen:
        return
    self.word_window_var.set(f"{Path(chosen).name} | 正在读取…")

    def loaded(path: Path, count: int) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.refresh_wordslist_display()
        words = self.parent._project_words
        for i, _editor in enumerate(self.editors):
            self._set_editor_membership_color(i, self.vars[i].get().strip() in words)
        self.parent.status_var.set(
            f"已选择 wordslist：{path}｜{count} 条；校对右侧参考词表已更新。"
        )

    def failed(exc: Exception) -> None:
        try:
            if self.winfo_exists():
                self.refresh_wordslist_display()
                messagebox.showerror("wordslist 读取失败", str(exc), parent=self)
        except tk.TclError:
            pass

    self.parent._request_wordslist_reload(
        Path(chosen), persist=True, redraw=True,
        on_done=loaded, on_error=failed,
    )


def _exact_reference_position(self, deps: ReviewReferenceDeps, word: str, near: int | None = None) -> int | None:
    key = (word or "").strip().casefold()
    if not key:
        return None
    positions = self.word_exact_indices.get(key, [])
    if not positions:
        return None
    if near is None:
        return positions[0]
    # Occurrences are appended in original list order. Inspect the two
    # neighbors of the insertion point and retain the earlier row on ties.
    index = bisect_left(positions, near)
    if index == 0:
        return positions[0]
    if index == len(positions):
        return positions[-1]
    before, after = positions[index - 1], positions[index]
    return before if near - before <= after - near else after


def _previous_page_reference_target(self, deps: ReviewReferenceDeps, active_index: int) -> int | None:
    read_pdic = deps.read_pdic
    pdic_path = deps.pdic_path
    """Infer a current-page reference position from preceding PDIC tail anchors."""
    project = self.parent.project
    current_page_index = int(self.parent.current_index)
    if not project or current_page_index <= 0:
        return None
    cached = self._previous_reference_base_cache
    if cached is not None and cached[0] == current_page_index:
        return None if cached[1] is None else cached[1] + max(0, active_index)

    # Compute the expected reference index of the first entry on this page
    # once, then reuse it for consecutive empty/error entries.
    skipped_entries = 0
    base: int | None = None
    for page_index in range(current_page_index - 1, max(-1, current_page_index - 6), -1):
        try:
            entries = read_pdic(pdic_path(project.images[page_index]))
        except Exception:
            entries = []
        for local_index in range(len(entries) - 1, -1, -1):
            pos = self._exact_reference_position(entries[local_index].word)
            if pos is None:
                continue
            distance_to_first = (len(entries) - local_index) + skipped_entries
            base = pos + distance_to_first
            break
        if base is not None:
            break
        skipped_entries += len(entries)
    self._previous_reference_base_cache = (current_page_index, base)
    return None if base is None else base + max(0, active_index)


def _current_wordslist_global_target(self, deps: ReviewReferenceDeps) -> int | None:
    if self.word_window_indices and self.word_highlight_index is not None:
        local = min(max(0, int(self.word_highlight_index)), len(self.word_window_indices) - 1)
        return self.word_window_indices[local]
    return None


def _sorted_reference_position(self, deps: ReviewReferenceDeps, word: str) -> int | None:
    reference_sort_key = deps.reference_sort_key
    """Binary-search the native page-less list by pinyin/alphabet key lazily."""
    stripped = (word or "").strip()
    words = self.parent.project.words if self.parent.project else []
    if not stripped or not words:
        return None
    # Use the primary pinyin/alphabet key only. Chinese dictionaries often
    # use their own secondary rule (tone, stroke count, radical, etc.) for
    # homophones, so imposing Unicode as a secondary comparison could make
    # an otherwise pinyin-sorted external list appear non-monotonic. Exact
    # spelling lookup above still places a known word precisely.
    key = reference_sort_key(stripped)[0]
    lo, hi = 0, len(words)
    cache = self.word_sort_key_cache
    while lo < hi:
        mid = (lo + hi) // 2
        mid_key = cache.get(mid)
        if mid_key is None:
            mid_key = reference_sort_key(words[mid])
            cache[mid] = mid_key
        if mid_key[0] < key:
            lo = mid + 1
        else:
            hi = mid
    return min(max(0, lo), len(words) - 1)


def _infer_sorted_reference_target(self, deps: ReviewReferenceDeps, active_index: int, current_word: str) -> int:
    """Locate an external page-less index by exact word / collation, not row offset."""
    words = self.parent.project.words if self.parent.project else []
    if not words:
        return 0

    near = self._current_wordslist_global_target()
    current_exact = self._exact_reference_position(current_word, near=near)
    if current_exact is not None:
        return current_exact

    previous_anchor: tuple[int, int] | None = None
    next_anchor: tuple[int, int] | None = None
    for index in range(active_index - 1, -1, -1):
        if index >= len(self.vars):
            continue
        pos = self._exact_reference_position(self.vars[index].get(), near=near)
        if pos is not None:
            previous_anchor = (index, pos)
            break
    for index in range(active_index + 1, len(self.vars)):
        pos = self._exact_reference_position(self.vars[index].get(), near=near)
        if pos is not None:
            next_anchor = (index, pos)
            break

    stripped = (current_word or "").strip()
    if stripped:
        target = self._sorted_reference_position(stripped)
        if target is not None:
            # Exact neighbouring terms are useful bounds, but never assume
            # one row in this dictionary equals one row in the external one.
            if previous_anchor and next_anchor and previous_anchor[1] <= next_anchor[1]:
                return max(previous_anchor[1], min(next_anchor[1], target))
            if previous_anchor and target < previous_anchor[1]:
                return previous_anchor[1]
            if next_anchor and target > next_anchor[1]:
                return next_anchor[1]
            return target

    if previous_anchor and next_anchor and previous_anchor[1] <= next_anchor[1]:
        return round((previous_anchor[1] + next_anchor[1]) / 2)
    if previous_anchor:
        return previous_anchor[1]
    if next_anchor:
        return next_anchor[1]
    if near is not None:
        return near
    return 0


def _infer_reference_target(self, deps: ReviewReferenceDeps, active_index: int, current_word: str) -> int:
    bisect = deps.bisect
    words = self.parent.project.words if self.parent.project else []
    if not words:
        return 0
    if self._effective_wordslist_locator_mode() == "sorted":
        return self._infer_sorted_reference_target(active_index, current_word)

    # Do not trust the current OCR/edit field first: it may be empty or a
    # valid-looking but wrong word. Neighbouring already-verified words are
    # stronger anchors for locating the auxiliary dictionary list.
    previous_anchor: tuple[int, int] | None = None
    next_anchor: tuple[int, int] | None = None
    for index in range(active_index - 1, -1, -1):
        if index >= len(self.vars):
            continue
        pos = self._exact_reference_position(self.vars[index].get())
        if pos is not None:
            previous_anchor = (index, pos)
            break
    for index in range(active_index + 1, len(self.vars)):
        pos = self._exact_reference_position(self.vars[index].get())
        if pos is not None:
            next_anchor = (index, pos)
            break

    if previous_anchor and next_anchor:
        prev_i, prev_pos = previous_anchor
        next_i, next_pos = next_anchor
        prev_estimate = prev_pos + (active_index - prev_i)
        next_estimate = next_pos - (next_i - active_index)
        if prev_pos < next_pos:
            target = round((prev_estimate + next_estimate) / 2)
            return max(prev_pos, min(next_pos, target))
        # If the two anchors conflict, the preceding verified entry is the
        # more natural typing direction and therefore wins.
        return prev_estimate
    if previous_anchor:
        prev_i, prev_pos = previous_anchor
        return prev_pos + (active_index - prev_i)
    if next_anchor:
        next_i, next_pos = next_anchor
        return next_pos - (next_i - active_index)

    # No usable surrounding word on this page. Use current content only now.
    current_exact = self._exact_reference_position(current_word)
    if current_exact is not None:
        return current_exact

    previous_page = self._previous_page_reference_target(active_index)
    if previous_page is not None:
        return previous_page

    # Last-resort fuzzy/collation position for a non-empty OCR result. Keep
    # the current virtual-list position for a blank field rather than jumping
    # back to the beginning of a 190k-word list.
    stripped = (current_word or "").strip()
    if stripped and self.sorted_word_keys:
        key = self._wordslist_lookup_key(stripped)
        pos = bisect.bisect_left(self.sorted_word_keys, key)
        pos = min(max(0, pos), len(self.sorted_word_indices) - 1)
        return self.sorted_word_indices[pos]
    if self.word_window_indices and self.word_highlight_index is not None:
        local = min(max(0, self.word_highlight_index), len(self.word_window_indices) - 1)
        return self.word_window_indices[local]
    return 0


def locate_reference_word(self, deps: ReviewReferenceDeps, word: str, active_index: int | None = None) -> None:
    if (getattr(self, "_prefetch_closed", False)
            or getattr(self, "_reference_index_pending", False)
            or not self.parent.project or not self.parent.project.words):
        return
    words = self.parent.project.words
    index = self.active_index if active_index is None else int(active_index)
    target = self._infer_reference_target(index, word)
    target = max(0, min(int(target), len(words) - 1))

    if target not in self.word_window_indices:
        self._show_wordslist_window(target)
        return
    local = target - self.word_window_start
    self.word_highlight_index = local
    self._set_word_list_highlight(local)

