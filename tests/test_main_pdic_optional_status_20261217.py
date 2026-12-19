"""Optional status publication cannot report confirmed text as unsaved."""
import tkinter as tk
from types import SimpleNamespace

from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
from picture_capture.models import Entry
from picture_capture.ui import main_pdic_persistence as owner


def test_autosave_keeps_pdic_commit_and_continues_ppp_when_word_count_cache_is_locked(tmp_path):
    page = tmp_path / "page.png"
    pdic = pdic_path(page)
    pages = (page.stem, "@", "@")
    write_pdic(pdic, [Entry("old", 12, 35)], 80, pages)
    status, events = [], []

    def fail_word_count(*args, **kwargs):
        assert [row.word for row in read_pdic(pdic)] == ["new", "another"]
        events.append("word status")
        raise PermissionError("synthetic denied word count cache")

    app = SimpleNamespace(
        project=object(), current_page=page, current_index=0, image=SimpleNamespace(width=80),
        entries=[Entry("new", 12, 35), Entry("another", 12, 55)], entry_editor_bindings=(),
        autosave_job=None, autosave_var=SimpleNamespace(get=lambda: True), _batch_active=False,
        review_window=None, status_var=SimpleNamespace(set=status.append),
        _sync_entry_editor_texts=lambda: None, _sort_entries_reading_order=lambda: None,
        pages_tuple=lambda: pages, _flush_pending_manual_override=lambda: None,
        _refresh_word_fill_check_from_line_count=fail_word_count,
        _update_page_row=lambda _: events.append("row"),
        _save_normalized_ppp=lambda **_: events.append("ppp") or True,
        toggle_autosave=lambda: events.append("rearm"),
    )
    deps = {"tk": tk, "pdic_path": pdic_path, "write_pdic": write_pdic}
    app.save_pdic = lambda **kw: owner.save_pdic(app, deps=deps, **kw)
    owner.autosave_tick(app, deps=deps)
    assert [row.word for row in read_pdic(pdic)] == ["new", "another"]
    assert events == ["word status", "row", "ppp", "rearm"]
    assert app._last_pdic_write_changed and not app._deferred_save_uncertain
    assert status[-1].startswith("已自动保存")
    assert "状态未刷新" in status[-1]


def test_deferred_commit_refresh_error_does_not_block_transition_or_evidence(tmp_path):
    from picture_capture.proofreading.deferred_save import flush_deferred_page_save

    page = tmp_path / "001.png"
    pages = (page.stem, "@", "@")
    path = pdic_path(page)
    write_pdic(path, [Entry("old", 12, 35)], 80, pages)
    notes, events = [], []
    project = SimpleNamespace(images=[page])

    def busy(*args, **kwargs):
        assert [entry.word for entry in read_pdic(path)] == ["edited"]
        raise PermissionError("word count sidecar is locked")

    app = SimpleNamespace(
        project=project, current_page=page, _deferred_save_job=None,
        _deferred_save_pdic_origin=(page, path.read_bytes()),
        _deferred_save_snapshot=(page, [Entry("edited", 12, 35)], 80, pages, 0),
        _flush_pending_manual_override=lambda: None,
        _refresh_word_fill_check_from_line_count=busy,
        _update_page_row=lambda _: events.append("row"),
        _flush_proofreading_candidate_evidence=lambda: events.append("evidence"),
        status_var=SimpleNamespace(set=notes.append),
    )
    flush_deferred_page_save(app, write_pdic=write_pdic, pdic_path=pdic_path)
    assert app._deferred_save_snapshot is None and [row.word for row in read_pdic(path)] == ["edited"]
    assert events == ["row", "evidence"]
    assert notes and notes[-1].startswith("词条已保存。")
    assert "状态未刷新" in notes[-1]
