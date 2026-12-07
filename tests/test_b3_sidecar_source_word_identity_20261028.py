"""G1 source-word + original source-pixel identity, synthetic data only."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.io.formats import pdic_path, write_pdic, read_pdic
from picture_capture.models import Entry
from picture_capture.persistence.project_storage import simplified_review_path_for_image
from picture_capture.proofreading import transactions as tx
from picture_capture.proofreading.simplified_review import (
    read_records, write_records, guarded_write_records,
    source_word_conflicts, validate_source_word_binding,
)
from picture_capture.ui import review_simplified_workflow as workflow


class Var:
    def __init__(self, value):
        self.value = value
    def get(self):
        return self.value
    def set(self, value):
        self.value = value


def case(tmp_path: Path):
    page = tmp_path / "test.png"
    page.write_bytes(b"synthetic image fingerprint, no scanned content")
    entry = Entry("old", 10, 20)
    write_pdic(pdic_path(page), [entry], 100, ("synthetic", "@", "@"))
    path = simplified_review_path_for_image(page)
    rows = {
        "10,20": {"x": 10, "y": 20, "source_word": "old",
                  "text": "a human correction", "manual": True},
        # A legacy orphan must be retained byte-for-byte, never attributed
        # to the live PDIC row at a *different* source pixel.
        "90,90": {"x": 90, "y": 90, "source_word": "former",
                  "text": "old orphan human text", "manual": True},
    }
    write_records(path, page.stem, rows)
    app = SimpleNamespace(
        current_page=page, current_index=0,
        project=SimpleNamespace(root=tmp_path), entries=[entry],
        image=SimpleNamespace(width=100),
        settings=SimpleNamespace(proofreading_event_capture=False),
        _batch_active=False, _pending_manual_override_payload=None,
        ocr_review_candidates=[], entry_editor_bindings=[],
        _manual_selection_path=lambda: tmp_path / "manual.json",
        _paddle_cache_path=lambda: tmp_path / "ocr.json",
        _sort_entries_reading_order=lambda: None,
        pages_tuple=lambda: ("synthetic", "@", "@"),
        _flush_pending_manual_override=lambda: None,
        _flush_proofreading_candidate_evidence=lambda: None,
        _flush_proofreading_add_evidence=lambda: None,
        _refresh_word_fill_check_from_line_count=lambda *a, **k: None,
        _update_page_row=lambda *a: None,
        status_var=Var(""),
    )
    review = SimpleNamespace(
        parent=app, vars=[Var("old")],
        row_entries=[entry], _rendered_page_stem=page.stem,
        _filter_rows_active=False,
        simplified_vars=[Var("a human correction")],
        simplified_manual_flags=[True],
        simplified_actual_values=["a human correction"],
        simplified_auto_refresh_flags=[False],
        simplified_editors=[object()], active_index=-1,
        _simplified_page_cache={page.stem: rows},
        _r3_simplified_source_bytes={page.stem: (path.resolve(), path.read_bytes())},
        _simplified_dirty_pages=set(),
        _simplified_display_from_value=lambda original, actual, manual: actual,
        _refresh_cc_simplified_comparison=lambda index: None,
    )
    review._bound_row_entries = lambda: app.entries
    review._simplified_page_records = lambda stem: review._simplified_page_cache[stem]
    review._commit_edits = lambda: None
    return page, path, entry, app, review


@pytest.mark.parametrize("saved_word,live_word,conflict", [
    ("old", "old", False), ("old", "NEW", True),
    ("old", "old ", True), ("", "old", True),
])
def test_same_pixel_not_same_word_is_not_human_ownership(saved_word, live_word, conflict):
    saved = {"source_word": saved_word, "manual": True, "text": "someone's correction"}
    assert source_word_conflicts(saved, live_word) is conflict
    assert source_word_conflicts(None, live_word) is False


def test_simplified_only_write_refuses_mismatched_existing_pdic_word(tmp_path):
    page, path, entry, app, review = case(tmp_path)
    entry.word = "new OCR word"
    write_pdic(pdic_path(page), [entry], 100, ("synthetic", "@", "@"))
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="来源词条"):
        guarded_write_records(page, path, page.stem, read_records(path), before)
    assert path.read_bytes() == before
    assert not tx._marker_present(tx._recovery_path(page))


def test_simplified_only_rejects_wrong_target_source_word(tmp_path):
    page, path, entry, app, review = case(tmp_path)
    proposed = read_records(path)
    proposed["10,20"]["source_word"] = "some other word"
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="来源词条"):
        guarded_write_records(page, path, page.stem, proposed, before)
    assert path.read_bytes() == before
    assert not tx._marker_present(tx._recovery_path(page))


@pytest.mark.parametrize("when", ["during_preview", "late_preview_readback"])
def test_independent_sidecar_write_never_binds_stale_pdic_after_race(
    tmp_path, monkeypatch, when,
):
    page, path, entry, app, review = case(tmp_path)
    old_sidecar = path.read_bytes()
    proposed = read_records(path)
    proposed["10,20"]["text"] = "our revised manual correction"
    external_pdic = None
    if when == "during_preview":
        original = write_records
        def writer(proposal, stem, rows):
            nonlocal external_pdic
            original(proposal, stem, rows)
            entry.word = "new foreign headword"
            write_pdic(pdic_path(page), [entry], 100, ("synthetic", "@", "@"))
            external_pdic = pdic_path(page).read_bytes()
        with pytest.raises(RuntimeError, match="PDIC"):
            guarded_write_records(page, path, page.stem, proposed, old_sidecar, writer=writer)
    else:
        # Freeze PDIC provenance, finish the preview, THEN emulate a foreign
        # replacement at the independent writer's final source readback.
        # This is a separate boundary from the injected serializer callback
        # above; it must refuse before creating a journal or changing sidecar.
        original_read = tx._bytes_or_absent
        checked = [0]
        def readback(target):
            nonlocal external_pdic
            if target == pdic_path(page):
                checked[0] += 1
                if checked[0] == 3:
                    entry.word = "new foreign headword"
                    write_pdic(pdic_path(page), [entry], 100, ("synthetic", "@", "@"))
                    external_pdic = pdic_path(page).read_bytes()
            return original_read(target)
        monkeypatch.setattr(tx, "_bytes_or_absent", readback)
        with pytest.raises(RuntimeError, match="PDIC"):
            guarded_write_records(page, path, page.stem, proposed, old_sidecar)
        assert checked[0] >= 3
    assert path.read_bytes() == old_sidecar
    assert pdic_path(page).read_bytes() == external_pdic
    assert not tx._marker_present(tx._recovery_path(page))


def test_independent_sidecar_healthy_same_word_reaches_journal_and_commits(
    tmp_path, monkeypatch,
):
    """Positive control: the fail-closed source-word guard is not a blanket veto."""
    page, path, entry, app, review = case(tmp_path)
    original = path.read_bytes()
    proposed = read_records(path)
    proposed["10,20"]["text"] = "confirmed newer manual"
    observed = []
    actual_stage = tx._stage_recovery
    def staged(*args, **kwargs):
        observed.append(tuple(x[0] for x in args[1]))
        return actual_stage(*args, **kwargs)
    monkeypatch.setattr(tx, "_stage_recovery", staged)
    committed = guarded_write_records(page, path, page.stem, proposed, original)
    assert observed == [("simplified",)]
    assert committed == path.read_bytes() != original
    assert read_records(path)["10,20"]["text"] == "confirmed newer manual"
    assert read_records(path)["90,90"]["text"] == "old orphan human text"
    assert pdic_path(page).read_bytes() is not None
    assert not tx._marker_present(tx._recovery_path(page))


