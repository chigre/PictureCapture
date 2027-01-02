"""Optional per-page OCR provenance after a verified focused PDIC save.

The filtered view does not own the current Main page's Entry objects.
Use only the captured project page, its scanned raw-cache witness, and
its exact prior/durable PDIC rows; never mutate the raw OCR cache.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from PIL import Image

from ..io.formats import canonical_pdic_word, native_text_bytes, parse_pdic_bytes, pdic_path, serialize_pdic_text
from ..persistence.project_storage import ocr_cache_root
from . import transactions
from .candidate_delete import _load_unambiguous_json
from .focused_crop_source_fingerprint import verify_focused_save_source
from .manual_selection_source import _validated_manual_selection

_OPTIONAL_ERRORS = (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError, OverflowError)


@dataclass
class FocusedWordPlan:
    blocked: bool = False
    cache: Path | None = None
    raw: bytes | None = None
    cache_resolution: str | None = None
    manual_resolution: str | None = None
    manual: Path | None = None
    before: bytes | None = None
    encoded: bytes | None = None
    target: Path | None = None
    expected: bytes | None = None
    rows: tuple = ()
    source: tuple | None = None


def prepare_focused_words(root, pages, index, changes):
    """Prepare optional records without writing or authorizing any PDIC edit."""
    try:
        page = pages[index]
        cache = ocr_cache_root(root) / f"{page.stem}.json"
        manual = cache.with_name(f"{cache.stem}_manual_selection.json")
        raw = transactions._bytes_or_absent(cache)
        if raw is None:
            # Ordinary hand-drawn pages need no OCR provenance.
            formerly_present = any(
                isinstance(w := change.get("_focused_scan_source_witness"), tuple)
                and len(w) == 4 and w[0] == "focused-scan-source-v1"
                and isinstance(w[2], tuple) and w[2][0] == "present"
                for change in changes
            )
            return FocusedWordPlan(blocked=formerly_present or transactions._bytes_or_absent(manual) is not None)
        # A current same-coordinate cache alone is not a receipt for the
        # candidate the user saw during this filter scan.
        expected_cache = ("present", str(cache.resolve()), sha256(raw).hexdigest())
        if any(
            not isinstance(w := change.get("_focused_scan_source_witness"), tuple)
            or len(w) != 4 or w[0] != "focused-scan-source-v1" or w[2] != expected_cache
            for change in changes
        ):
            return FocusedWordPlan(blocked=True)
        if sum(p.stem.casefold() == page.stem.casefold() for p in pages) != 1:
            # Both images map to the same legacy stem-owned cache.
            return FocusedWordPlan(blocked=True)
        candidate_rows = _load_unambiguous_json(raw)["review_candidates"]
        if not isinstance(candidate_rows, list):
            raise ValueError("invalid candidate list")
        by_xy, by_id = defaultdict(list), defaultdict(list)
        for candidate in candidate_rows:
            if not isinstance(candidate, dict):
                continue
            cid = candidate.get("candidate_id")
            x, y = candidate.get("source_x"), candidate.get("source_y")
            if cid:
                by_id[str(cid)].append(candidate)
            if type(x) is int and type(y) is int:
                by_xy[(x, y)].append(candidate)
        if not any(by_xy[(c["x"], c["y"])] for c in changes):
            return None
        target = pdic_path(page)
        old = transactions._bytes_or_absent(target)
        if old is None:
            return FocusedWordPlan(blocked=True)
        rows = parse_pdic_bytes(target, old)
        by_point = defaultdict(list)
        for row in rows:
            by_point[(row.x, row.y)].append(row)
        if manual.is_symlink():
            return FocusedWordPlan(blocked=True)
        before, payload = _validated_manual_selection(manual, page.stem)
        plan = FocusedWordPlan(cache=cache, raw=raw, cache_resolution=expected_cache[1],
                               manual=manual, manual_resolution=str(manual.resolve()),
                               before=before, target=target)
        planned_rows = []
        changed = False
        for change in changes:
            x, y = change["x"], change["y"]
            original, word = change["original_word"], canonical_pdic_word(change["new_word"])
            matches = by_point[(x, y)]
            if (type(x) is not int or type(y) is not int or len(matches) != 1
                    or matches[0].word != original):
                # The canonical writer may resolve duplicate coordinates by
                # prior word; that is NOT unique OCR candidate ownership.
                return FocusedWordPlan(blocked=True)
            matches[0].word = word
            planned_rows.append((index, x, y, word))
            candidates = by_xy[(x, y)]
            if word == original or not candidates:
                continue
            if len(candidates) != 1:
                plan.blocked = True
                continue
            cid = candidates[0].get("candidate_id")
            if not isinstance(cid, str) or not cid or len(by_id[cid]) != 1:
                plan.blocked = True
                continue
            prior = payload["overrides"].get(cid)
            if cid in payload["overrides"] and (
                not isinstance(prior, dict) or set(prior) - {"selected", "word", "engine"}
                or prior.get("selected") is not True or not isinstance(prior.get("word"), str)
                or not isinstance(prior.get("engine"), str)
                or canonical_pdic_word(prior["word"]) != original
            ):
                plan.blocked = True
                continue
            if prior is None and candidates[0].get("selected") is not True:
                # An unselected raw proposal is not an established PDIC
                # owner just because a manually drawn line shares its XY.
                plan.blocked = True
                continue
            payload["overrides"][cid] = {"selected": True, "word": word, "engine": "manual"}
            changed = True
        if not changed:
            return plan if plan.blocked else None
        with Image.open(page) as opened:
            width = opened.width
        links = (page.stem, pages[index-1].stem if index else "@",
                 pages[index+1].stem if index+1 < len(pages) else "@")
        plan.expected = native_text_bytes(serialize_pdic_text(rows, width, links))
        plan.rows = tuple(planned_rows)
        plan.source = changes[0].get("_focused_save_source_witness")
        payload["page"] = page.stem
        plan.encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        if transactions._bytes_or_absent(target) != old:
            return FocusedWordPlan(blocked=True)
        return plan
    except _OPTIONAL_ERRORS:
        return FocusedWordPlan(blocked=True)


def finish_focused_words(page, plan, saved, *, session_current):
    """Called only after the actual writer returns verified rows.

    A failure is an optional-record warning, never PDIC uncertainty.
    Preserve foreign bytes; do not roll back an already saved human word.
    """
    if plan is None:
        return False
    if plan.encoded is None:
        return plan.blocked
    try:
        verify_focused_save_source(page, plan.source)
        if (not session_current() or tuple(saved) != plan.rows
                or transactions._bytes_or_absent(plan.target) != plan.expected
                or str(plan.cache.resolve()) != plan.cache_resolution
                or str(plan.manual.resolve()) != plan.manual_resolution
                or plan.manual.is_symlink()
                or transactions._bytes_or_absent(plan.cache) != plan.raw
                or transactions._bytes_or_absent(plan.manual) != plan.before):
            return True
        if plan.encoded != plan.before:
            try:
                transactions._atomic_bytes(plan.manual, plan.encoded)
            except OSError:
                # A replacement may have completed before the writer raised.
                # The same exact readback below is required in either case.
                pass
        verify_focused_save_source(page, plan.source)
        return (plan.blocked
                or transactions._bytes_or_absent(plan.target) != plan.expected
                or str(plan.cache.resolve()) != plan.cache_resolution
                or str(plan.manual.resolve()) != plan.manual_resolution
                or plan.manual.is_symlink()
                or transactions._bytes_or_absent(plan.cache) != plan.raw
                or transactions._bytes_or_absent(plan.manual) != plan.encoded)
    except _OPTIONAL_ERRORS:
        return True
