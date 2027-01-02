"""Direct Save/Next integration and independent sidecar writer regression."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from picture_capture.io.formats import pdic_path, write_pdic
from picture_capture.models import Entry
from picture_capture.persistence.project_storage import simplified_review_path_for_image
from picture_capture.proofreading.transactions import _recovery_path
from picture_capture.proofreading import direct_review_save as bundle


def case(tmp_path):
    page = tmp_path / "synthetic.png"
    page.write_bytes(b"synthetic-only-not-private-pixels")
    entry = Entry("old", 10, 20)
    write_pdic(pdic_path(page), [entry], 100, ("synthetic", "@", "@"))
    app = SimpleNamespace(
        current_page=page, project=SimpleNamespace(root=tmp_path, images=[page]),
        entries=[entry], image=SimpleNamespace(width=100), current_index=0,
        settings=SimpleNamespace(proofreading_event_capture=False),
        _batch_active=False, _pending_manual_override_payload=None,
        ocr_review_candidates=[], entry_editor_bindings=[],
        _manual_selection_path=lambda: tmp_path / "manual_selection.json",
        _paddle_cache_path=lambda: tmp_path / "ocr.json",
        _sort_entries_reading_order=lambda: None,
        pages_tuple=lambda: ("synthetic", "@", "@"),
        _flush_pending_manual_override=lambda: None,
        _flush_proofreading_candidate_evidence=lambda: None,
        _flush_proofreading_add_evidence=lambda: None,
        _refresh_word_fill_check_from_line_count=lambda *args, **kwargs: None,
        _update_page_row=lambda *args: None,
        status_var=SimpleNamespace(set=lambda *args: None),
    )
    vars = [SimpleNamespace(get=lambda: "new")]
    records = {"10,20": {"x": 10, "y": 20, "source_word": "old", "text": "manual", "manual": True}}
    review = SimpleNamespace(
        parent=app, _rendered_page_stem=page.stem, vars=vars,
        _filter_rows_active=False, _bound_row_entries=lambda: app.entries,
        _simplified_page_cache={page.stem: records},
        _simplified_dirty_pages={page.stem},
        simplified_manual_flags=[True], simplified_actual_values=["manual"],
        _auto_simplified_value=lambda word: "converted:" + word,
        _simplified_page_records=lambda stem: review._simplified_page_cache[stem],
    )
    def change():
        entry.word = "new"
        records["10,20"]["source_word"] = "new"
    review._commit_edits = change
    return page, entry, review


def test_direct_simplified_save_binds_to_captured_pdic_not_transient_reread(tmp_path, monkeypatch):
    from picture_capture.io import formats
    from picture_capture.proofreading.simplified_review import guarded_write_records

    page, entry, review = case(tmp_path)
    path = simplified_review_path_for_image(page)
    pdic = pdic_path(page)
    original = pdic.read_bytes()
    transient = original.replace(b"old#", b"foreign#", 1)
    assert transient != original
    original_reader = formats.read_pdic

    def transient_reader(filename):
        # A separately reopened file can be a different version even if
        # the following readback sees the original bytes again.
        pdic.write_bytes(transient)
        try:
            return original_reader(filename)
        finally:
            pdic.write_bytes(original)

    monkeypatch.setattr(formats, "read_pdic", transient_reader)
    records = {"10,20": {
        "x": 10, "y": 20, "source_word": "foreign",
        "text": "人工校对", "manual": True,
    }}
    with pytest.raises(RuntimeError, match="来源词条"):
        guarded_write_records(page, path, page.stem, records, None)
    assert pdic.read_bytes() == original
    assert not path.exists()
    assert not _recovery_path(page).exists()


class _EditableText:
    def __init__(self, text):
        self.text = text
    def get(self):
        return self.text
    def set(self, value):
        self.text = value
    def delete(self, *_args):
        self.text = ""
    def insert(self, _pos, value):
        self.text = value


def _real_r3_two_view_fixture(tmp_path):
    """Exercise production page lifecycle + editor + R3 paired file writer."""
    from picture_capture.proofreading.main_editor_sync import commit_proofread_entries
    from picture_capture.proofreading.simplified_review import entry_key
    from picture_capture.ui import review_page_lifecycle, review_simplified_workflow

    page, entry, review = case(tmp_path)
    app = review.parent
    app.settings.review_zoom_percent = 100
    app.settings.to_json = lambda *_a: None
    app._foreground_batch_state = lambda *_a: "idle"
    app._claim_page_for_manual_edit = lambda: True
    app.entry_editor_bindings = []
    app.review_window = review
    app.redraw = lambda: None
    review.winfo_exists = lambda: True
    review.vars = [_EditableText("old")]
    review.row_entries = [entry]
    review.simplified_vars = [_EditableText("manual")]
    review._simplified_display_from_value = lambda word, value, manual: value
    review._capture_simplified_edits = lambda stem: review_simplified_workflow._capture_simplified_edits(
        review, SimpleNamespace(simplified_entry_key=entry_key), stem,
    )
    review._commit_edits = lambda: commit_proofread_entries(review)
    review._review_evidence_before_save = lambda: None
    review._review_evidence_after_save = lambda _before: None
    review._stored_review_zoom_percent = lambda: 100
    deps = SimpleNamespace(settings_path=lambda root: root / "project-settings.json")
    review.save = lambda **kwargs: review_page_lifecycle.save(review, deps, **kwargs)
    return page, entry, review, app


def test_real_r3_save_click_commits_both_original_and_simplified(tmp_path):
    from picture_capture.proofreading.simplified_review import read_records
    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    review.vars[0].set("校对界面人工新词")
    assert review.save(redraw_main=False) is True
    assert entry.word == "校对界面人工新词"
    assert "校对界面人工新词" in pdic_path(page).read_text(encoding="utf-8")
    row = read_records(simplified_review_path_for_image(page))["10,20"]
    assert row["source_word"] == "校对界面人工新词"
    assert row["text"] == "converted:校对界面人工新词"
    assert not _recovery_path(page).exists()


@pytest.mark.parametrize("audit_text", ["[]", "null", '"not an object"', "42", "{", None])
def test_optional_ocr_snapshot_cannot_block_review_save(tmp_path, audit_text):
    from hashlib import sha256

    from picture_capture.io.formats import read_pdic
    from picture_capture.ocr.final_decisions import final_decisions_path
    from picture_capture.proofreading.simplified_review import read_records
    from picture_capture.ui import review_page_lifecycle

    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    app.settings.proofreading_event_capture = True
    cache = app._paddle_cache_path()
    cache.write_text('{"signature":"synthetic"}', encoding="utf-8")
    audit = final_decisions_path(cache)
    if audit_text is not None:
        audit.write_text(audit_text, encoding="utf-8")
    before_image = sha256(page.read_bytes()).hexdigest()
    before_cache = cache.read_bytes()
    deps = SimpleNamespace(pdic_path=pdic_path, read_pdic=read_pdic)
    # Exercise the production pre-save evidence reader rather than the
    # fixture's default no-op. Journal publication is a separate contract.
    review._review_evidence_before_save = lambda: review_page_lifecycle._review_evidence_before_save(review, deps)
    review.vars[0].set("human correction")
    assert review.save(redraw_main=False) is True
    assert entry.word == "human correction"
    assert read_pdic(pdic_path(page))[0].word == "human correction"
    record = read_records(simplified_review_path_for_image(page))["10,20"]
    assert record["source_word"] == "human correction"
    assert record["text"] == "converted:human correction"
    assert not review._simplified_dirty_pages
    assert not review._r3_autosave_unconfirmed
    assert review._review_evidence_source_fingerprints is None
    assert sha256(page.read_bytes()).hexdigest() == before_image
    assert cache.read_bytes() == before_cache
    assert not _recovery_path(page).exists()
    if audit_text is None:
        assert not audit.exists()
    else:
        assert audit.read_text(encoding="utf-8") == audit_text


def test_real_main_save_click_with_open_review_uses_paired_r3_transaction(tmp_path):
    from picture_capture.ui import main_pdic_persistence
    from picture_capture.proofreading.simplified_review import read_records
    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    widget = _EditableText("主界面输入但尚未提交")
    app.entry_editor_bindings = [(widget, entry)]
    main_pdic_persistence.save_pdic(app, deps={
        "tk": SimpleNamespace(TclError=RuntimeError),
        "pdic_path": pdic_path,
        "write_pdic": lambda *_a: pytest.fail("unpaired main file writer must not run"),
    })
    assert entry.word == widget.get()
    assert review.vars[0].get() == widget.get()
    assert widget.get() in pdic_path(page).read_text(encoding="utf-8")
    assert read_records(simplified_review_path_for_image(page))["10,20"]["source_word"] == widget.get()
    assert not _recovery_path(page).exists()


@pytest.mark.parametrize("mode", ["review-edit", "model-save", "model-autosave"])
def test_real_save_uses_current_text_without_historical_main_model_proof(tmp_path, monkeypatch, mode):
    """A dirty Review wins; a clean old widget follows a newer live Entry."""
    from picture_capture.io import formats
    from picture_capture.proofreading.simplified_review import read_records, write_records
    from picture_capture.ui import review_page_lifecycle

    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    review._review_render_original_words = {id(entry): entry.word}
    entry.word = "当前主界面新词"
    widget = _EditableText(entry.word if mode == "review-edit" else "old")
    app.entry_editor_bindings = [(widget, entry)] if mode != "model-autosave" else []
    expected = entry.word
    if mode == "review-edit":
        expected = "当前校对词"
        review.vars[0].set(expected)
    elif mode == "model-save":
        # A previously equal automatic value uses a check-mark. It is not
        # an explicit manual edit when the original model changes.
        review.simplified_manual_flags[0] = False
        review.simplified_actual_values[0] = "old"
        review.simplified_vars[0].set("√")
        review._simplified_display_from_value = lambda original, actual, manual: (
            "√" if not manual and original == actual else actual
        )
        review._simplified_page_cache[page.stem]["10,20"].update(text="old", manual=False)
    write_records(simplified_review_path_for_image(page), page.stem,
                  review._simplified_page_cache[page.stem])
    # Prove the autosave case does not depend on an already-dirty simplified page.
    review._simplified_dirty_pages.clear()
    with monkeypatch.context() as historical_read:
        historical_read.setattr(formats, "read_pdic",
            lambda *_a: pytest.fail("ordinary Save must not reopen historical PDIC"))
        if mode == "model-autosave":
            assert review_page_lifecycle.autosave_commit(review, None) is True
        else:
            assert review.save(redraw_main=False) is True
    assert entry.word == review.vars[0].get() == expected
    if app.entry_editor_bindings:
        assert widget.get() == expected
    assert formats.read_pdic(pdic_path(page))[0].word == expected
    record = read_records(simplified_review_path_for_image(page))["10,20"]
    assert record["source_word"] == expected
    assert record["text"] == "converted:" + expected
    assert record["manual"] is False
    assert review._review_render_original_words == {id(entry): expected}
    assert not review._r3_autosave_unconfirmed
    assert not review._simplified_dirty_pages
    assert not _recovery_path(page).exists()


def test_real_r3_conflicting_windows_refuse_and_preserve_both_inputs(tmp_path):
    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    review.vars[0].set("校对界面不同版本")
    widget = _EditableText("主界面不同版本")
    app.entry_editor_bindings = [(widget, entry)]
    before = pdic_path(page).read_bytes()
    assert review.save(redraw_main=False) is False
    assert entry.word == "old"
    assert review.vars[0].get() == "校对界面不同版本"
    assert widget.get() == "主界面不同版本"
    assert pdic_path(page).read_bytes() == before
    assert not _recovery_path(page).exists()


def _lifecycle_widget_case(tmp_path):
    import tkinter as tk
    from picture_capture.proofreading.main_editor_sync import commit_proofread_entries
    from picture_capture.proofreading.simplified_review import entry_key
    from picture_capture.ui import review_simplified_workflow

    page, entry, review = case(tmp_path)
    app = review.parent
    app._foreground_batch_state = lambda _index: "idle"
    app.settings.to_json = lambda _path: None
    review._review_evidence_before_save = lambda: None
    review._review_evidence_after_save = lambda _evidence: None
    review._stored_review_zoom_percent = lambda: 100
    simplified_deps = SimpleNamespace(simplified_entry_key=entry_key)
    review._capture_simplified_edits = lambda stem: review_simplified_workflow._capture_simplified_edits(
        review, simplified_deps, stem,
    )
    review._simplified_display_from_value = lambda original, actual, manual: actual or original
    review._commit_edits = lambda: commit_proofread_entries(review)
    review.row_entries = [entry]
    review._bound_row_entries = lambda: list(review.row_entries)
    tcl = tk.Tcl()
    review.vars = [tk.StringVar(master=tcl, value="new")]
    review.simplified_vars = [tk.StringVar(master=tcl, value="manual")]
    deps = SimpleNamespace(settings_path=lambda root: root / "synthetic-settings.json")
    return page, entry, review, tcl, deps


def test_verified_prepublication_failure_can_retry_after_tk_rebind(tmp_path, monkeypatch):
    import tkinter as tk
    from picture_capture.io.formats import read_pdic
    from picture_capture.proofreading.simplified_review import read_records
    from picture_capture.ui import review_page_lifecycle

    page, entry, review, tcl, deps = _lifecycle_widget_case(tmp_path)
    app = review.parent
    old_pdic = pdic_path(page).read_bytes()
    real_publish = bundle._publish

    def refuse(_path, _data):
        raise OSError("synthetic pre-publication write failure")

    with monkeypatch.context() as failed_write:
        failed_write.setattr(bundle, "_publish", refuse)
        assert review_page_lifecycle.save(review, deps, redraw_main=False) is False
    assert not getattr(app, "_deferred_save_uncertain", False)
    assert getattr(review, "_r3_autosave_unconfirmed", False) is True
    assert review.vars[0].get() == "new" and entry.word == "old"
    assert pdic_path(page).read_bytes() == old_pdic
    assert not _recovery_path(page).exists()

    review.vars = [tk.StringVar(master=tcl, value="new")]
    review.simplified_vars = [tk.StringVar(master=tcl, value="manual")]
    assert bundle._publish is real_publish
    assert review_page_lifecycle.save(review, deps, redraw_main=False) is True
    assert review._r3_autosave_unconfirmed is False
    assert [(row.word, row.x, row.y) for row in read_pdic(pdic_path(page))] == [("new", 10, 20)]
    records = read_records(simplified_review_path_for_image(page))
    assert records["10,20"]["source_word"] == "new"
    assert records["10,20"]["text"] == "converted:new"
    assert not _recovery_path(page).exists()


def test_current_text_saves_despite_missing_derived_manual_flag(tmp_path):
    from picture_capture.io.formats import read_pdic
    from picture_capture.proofreading.simplified_review import read_records
    from picture_capture.ui import review_page_lifecycle

    page, row, review, _tcl, deps = _lifecycle_widget_case(tmp_path)
    review.simplified_vars[0].set("latest manual correction")
    review.simplified_manual_flags.clear()
    assert review_page_lifecycle.save(review, deps, redraw_main=False) is True
    assert not review._r3_autosave_unconfirmed
    assert read_pdic(pdic_path(page))[0].word == "new"
    assert read_records(simplified_review_path_for_image(page))["10,20"]["text"] == "latest manual correction"

@pytest.mark.parametrize("opencc_available", [True, False])
def test_direct_save_then_next_page_without_historical_snapshot(tmp_path, monkeypatch, opencc_available):
    from picture_capture.proofreading import transactions
    from picture_capture.proofreading.simplified_review import read_records, write_records
    from picture_capture.ui import review_page_lifecycle

    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    path = simplified_review_path_for_image(page)
    write_records(path, page.stem, {"10,20": {
        "x": 10, "y": 20, "source_word": "unrelated historical original",
        "text": "manual", "manual": True,
    }})
    review.vars[0].set("changed original")
    app.status_var = _EditableText("")
    if not opencc_available:
        review._auto_simplified_value = lambda _word: None
        def evidence_failed(_previous):
            raise OSError("optional journal failure")
        review._review_evidence_after_save = evidence_failed
    monkeypatch.setattr(transactions, "snapshot_review",
        lambda *a, **kw: pytest.fail("ordinary save must not take a historical snapshot"))
    calls = []
    review._take_prefetched_page = lambda *_: None
    app.change_page = lambda delta, **kw: calls.append((delta, kw))
    review_page_lifecycle.change_page(review, None, 1)
    # A cache miss must not carry a completed save across the asynchronous
    # boundary. The old editor can still receive text before page commit.
    assert calls == [(1, {"current_already_saved": False, "async_allowed": True})]
    assert entry.word == "changed original"
    record = read_records(path)["10,20"]
    if opencc_available:
        assert record["text"] == "converted:changed original"
        assert record["source_word"] == "changed original"
    else:
        assert record["text"] == "changed original"
        assert record["source_word"] == ""
        assert "OpenCC不可用" in app.status_var.get()
        assert "操作日志写入失败" in app.status_var.get()
    assert not review._r3_autosave_unconfirmed
    assert not _recovery_path(page).exists()
