"""Direct-save regression: visible textbox text wins over old R3 sources.

Synthetic PDIC and simplified JSON, real persistence serializers.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
from picture_capture.models import Entry
from picture_capture.persistence.project_storage import simplified_review_path_for_image
from picture_capture.proofreading import direct_review_save
from picture_capture.proofreading.simplified_review import read_records, write_records
from picture_capture.ui import review_simplified_workflow


class Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def case(tmp_path, *, old="原詞", original="新詞", shown="新简体", actual="旧简体",
         manual=True, source_word="前一版本"):
    page = tmp_path / "test.png"
    page.write_bytes(b"synthetic-page")
    row = Entry(old, 10, 20)
    write_pdic(pdic_path(page), [row], 100, (page.stem, "@", "@"))
    sidecar = simplified_review_path_for_image(page)
    write_records(sidecar, page.stem, {
        "10,20": {
            "x": 10, "y": 20, "source_word": source_word,
            "text": actual, "manual": manual,
        }
    })
    status = Value("")
    app = SimpleNamespace(
        current_page=page, current_index=0,
        project=SimpleNamespace(root=tmp_path), entries=[row],
        image=SimpleNamespace(width=100),
        pages_tuple=lambda: (page.stem, "@", "@"),
        entry_editor_bindings=[], status_var=status,
        _refresh_word_fill_check_from_line_count=lambda *a, **kw: None,
        _update_page_row=lambda *a, **kw: None,
    )
    review = SimpleNamespace(
        parent=app, _rendered_page_stem=page.stem,
        row_entries=[row], vars=[Value(original)],
        simplified_vars=[Value(shown)],
        simplified_actual_values=[actual],
        simplified_manual_flags=[manual],
        simplified_auto_refresh_flags=[False],
        _simplified_dirty_pages={page.stem},
        _simplified_page_cache={},
        _auto_simplified_value=lambda word: {"改詞": "改词", "新詞": "新词"}.get(word, word),
        _simplified_display_from_value=lambda word, value, manual:
            review_simplified_workflow._simplified_display_from_value(
                None, word, value, manual,
            ),
    )
    review._bound_row_entries = lambda: list(review.row_entries)
    return page, sidecar, row, review


def test_original_and_simplified_textboxes_are_saved_despite_detached_history(tmp_path):
    page, sidecar, row, review = case(tmp_path)
    assert direct_review_save.direct_save_review(review)
    assert row.word == "新詞"
    assert read_pdic(pdic_path(page))[0].word == "新詞"
    assert read_records(sidecar)["10,20"] == {
        "x": 10, "y": 20, "source_word": "新詞",
        "text": "新简体", "manual": True,
    }
    assert review.parent.status_var.get().startswith("校对保存成功")


def test_untouched_equal_word_symbol_reopens_as_equal_simplified_word(tmp_path):
    page, sidecar, row, review = case(
        tmp_path, old="原詞", original="改詞", shown="√", actual="原詞",
        manual=False, source_word="历史版本",
    )
    direct_review_save.direct_save_review(review)
    assert read_pdic(pdic_path(page))[0].word == "改詞"
    saved = read_records(sidecar)["10,20"]
    assert saved["source_word"] == "改詞"
    assert saved["text"] == "改词"  # changed original is converted, not copied from old √
    assert saved["manual"] is False


def test_simplified_only_edit_saves_exact_displayed_text(tmp_path):
    page, sidecar, _row, review = case(
        tmp_path, old="原詞", original="原詞", shown="人工修正",
        actual="旧转换", manual=False, source_word="不相符的来源",
    )
    direct_review_save.direct_save_review(review)
    assert read_records(sidecar)["10,20"]["text"] == "人工修正"
    assert read_records(sidecar)["10,20"]["manual"] is True
    assert read_pdic(pdic_path(page))[0].word == "原詞"


@pytest.mark.parametrize(("typed", "durable"), [
    ("C#教程", "C＃教程"),
    ("甲\r\n乙", "甲  乙"),
    ("甲\u2028乙#丙\u2029丁", "甲 乙＃丙 丁"),
])
def test_ordinary_save_keeps_original_and_manual_simplified_bound(tmp_path, typed, durable):
    page, sidecar, row, review = case(
        tmp_path, original=typed, shown="本次#人工\u2028修正",
    )
    assert direct_review_save.direct_save_review(review)
    assert read_pdic(pdic_path(page))[0].word == row.word == review.vars[0].get() == durable
    assert read_records(sidecar)["10,20"] == {
        "x": 10, "y": 20, "source_word": durable,
        "text": "本次#人工\u2028修正", "manual": True,
    }
    persisted = pdic_path(page).read_bytes(), sidecar.read_bytes()
    assert direct_review_save.direct_save_review(review)
    assert (pdic_path(page).read_bytes(), sidecar.read_bytes()) == persisted


@pytest.mark.parametrize(("source", "display", "expected_text", "expected_manual"), [
    ("C#教程", "C＃教程", "人工保留", True),
    ("甲\n乙", "甲 乙", "人工保留", True),
    ("C#教程", "C＃进阶教程", "C＃进阶教程", False),
    ("C＃教程", "C#教程", "C＃教程", False),
])
def test_legacy_source_recovers_manual_only_for_actual_canonical_original(
    tmp_path, source, display, expected_text, expected_manual,
):
    old = "C＃教程" if display == "C#教程" else display
    page, sidecar, row, review = case(
        tmp_path, old=old, original=display, shown="人工保留", actual="人工保留",
        source_word=source,
    )
    review._review_render_original_words = {id(row): old}
    review._simplified_page_cache[page.stem] = read_records(sidecar)
    review._simplified_page_records = lambda stem: review._simplified_page_cache[stem]
    deps = SimpleNamespace(simplified_entry_key=lambda x, y: f"{x},{y}")
    review_simplified_workflow._refresh_simplified_for_index(review, deps, 0)
    assert direct_review_save.direct_save_review(review)
    saved = read_records(sidecar)["10,20"]
    assert saved["source_word"] == old
    assert saved["text"] == expected_text
    assert saved["manual"] is expected_manual


def test_save_does_not_replace_newer_edits_with_the_canonicalized_snapshot(tmp_path, monkeypatch):
    page, sidecar, row, review = case(
        tmp_path, original="C#教程", shown="保存的简体",
    )
    real_publish = direct_review_save._publish

    def publish_with_new_input(path, payload):
        real_publish(path, payload)
        if path == sidecar:
            review.vars[0].set("新的#原词")
            review.simplified_vars[0].set("旧简体")  # Explicitly restore the earlier value.

    monkeypatch.setattr(direct_review_save, "_publish", publish_with_new_input)
    assert direct_review_save.direct_save_review(review)
    assert read_pdic(pdic_path(page))[0].word == row.word == "C＃教程"
    assert read_records(sidecar)["10,20"]["text"] == "保存的简体"
    assert review.vars[0].get() == "新的#原词"
    assert review.simplified_vars[0].get() == "旧简体"
    assert page.stem in review._simplified_dirty_pages

    monkeypatch.setattr(direct_review_save, "_publish", real_publish)
    assert direct_review_save.direct_save_review(review)
    assert read_pdic(pdic_path(page))[0].word == "新的＃原词"
    assert read_records(sidecar)["10,20"]["text"] == "旧简体"


def test_failed_second_file_write_rolls_back_and_preserves_textboxes(
    tmp_path, monkeypatch,
):
    page, sidecar, row, review = case(tmp_path)
    pdic_before, sidecar_before = pdic_path(page).read_bytes(), sidecar.read_bytes()
    actual_publish = direct_review_save._publish
    attempts = []

    def fail_second(path, content):
        attempts.append(path)
        if path == sidecar:
            raise OSError("synthetic disk error")
        return actual_publish(path, content)

    monkeypatch.setattr(direct_review_save, "_publish", fail_second)
    with pytest.raises(OSError, match="synthetic disk error"):
        direct_review_save.direct_save_review(review)
    assert pdic_path(page).read_bytes() == pdic_before
    assert sidecar.read_bytes() == sidecar_before
    assert row.word == "原詞"
    assert review.vars[0].get() == "新詞"
    assert review.simplified_vars[0].get() == "新简体"


def test_stale_render_mapping_is_not_saved_into_wrong_entry(tmp_path):
    page, sidecar, row, review = case(tmp_path)
    prior = pdic_path(page).read_bytes(), sidecar.read_bytes()
    review.row_entries = [Entry("unrelated", 10, 20)]
    with pytest.raises(RuntimeError, match="加载|刷新"):
        direct_review_save.direct_save_review(review)
    assert (pdic_path(page).read_bytes(), sidecar.read_bytes()) == prior


def test_direct_writer_can_repeat_save_without_legacy_r3_source_prompt(tmp_path, monkeypatch):
    page, sidecar, _row, review = case(tmp_path)
    direct_review_save.direct_save_review(review)
    saved = pdic_path(page).read_bytes(), sidecar.read_bytes()
    monkeypatch.setattr(direct_review_save, "replace",
        lambda *_a, **_kw: pytest.fail("unchanged Entry must not be copied"))
    monkeypatch.setattr(direct_review_save, "_publish",
        lambda *_a: pytest.fail("unchanged files must not be rewritten"))
    assert direct_review_save.direct_save_review(review)
    assert (pdic_path(page).read_bytes(), sidecar.read_bytes()) == saved
    assert read_pdic(pdic_path(page))[0].word == "新詞"
    assert read_records(sidecar)["10,20"]["text"] == "新简体"


@pytest.mark.parametrize("injection", ["after_record_read", "after_pdic_publish"])
def test_direct_save_rejects_late_foreign_manual_sidecar_revision(
    tmp_path, monkeypatch, injection,
):
    """A newer HUMAN sidecar revision must not be replaced by a stale proposal.

    Both mutations are purely synthetic: once during record reading, once
    after this direct writer publishes PDIC but before its sidecar write.
    The original and simplified input text must remain visible for retry.
    """
    page, sidecar, row, review = case(tmp_path)
    pdic_before = pdic_path(page).read_bytes()
    externally_saved = {}

    def foreign_human_write():
        write_records(sidecar, page.stem, {
            "10,20": {
                "x": 10, "y": 20, "source_word": "独立历史来源",
                "text": "外部人工修订", "manual": True,
            }
        })
        externally_saved["bytes"] = sidecar.read_bytes()

    if injection == "after_record_read":
        original_reader = direct_review_save.parse_records_with_collisions

        def race_after_record_read(raw):
            assert raw == sidecar.read_bytes()
            snapshot = original_reader(raw)
            foreign_human_write()
            return snapshot

        monkeypatch.setattr(
            direct_review_save, "parse_records_with_collisions", race_after_record_read,
        )
    else:
        original_publisher = direct_review_save._publish

        def race_after_pdic_publish(path, content):
            result = original_publisher(path, content)
            if path == pdic_path(page) and "bytes" not in externally_saved:
                foreign_human_write()
            return result

        monkeypatch.setattr(
            direct_review_save, "_publish", race_after_pdic_publish,
        )

    with pytest.raises(OSError):
        direct_review_save.direct_save_review(review)

    assert "bytes" in externally_saved
    assert sidecar.read_bytes() == externally_saved["bytes"]
    assert pdic_path(page).read_bytes() == pdic_before
    assert row.word == "原詞"
    assert review.vars[0].get() == "新詞"
    assert review.simplified_vars[0].get() == "新简体"

@pytest.mark.parametrize("old_manual", [False, True])
@pytest.mark.parametrize("historical_source", ["原詞", "過時來源"])
@pytest.mark.parametrize("available", [True, False])
def test_changed_original_regenerates_without_history_or_opencc_gate(
    tmp_path, old_manual, historical_source, available,
):
    page, sidecar, row, review = case(
        tmp_path, shown="旧简体", actual="旧简体",
        manual=old_manual, source_word=historical_source,
    )
    review._auto_simplified_value = lambda word: "新词" if available else None
    # Exercise the shared timer with the direct writer, not a second writer.
    # Its success notification must preserve the OpenCC warning.
    from picture_capture.ui import main_pdic_persistence
    import tkinter as tk
    app = review.parent
    app.autosave_job = "scheduled"
    app.autosave_var = Value(True)
    app._batch_active = False
    app.review_window = review
    review.winfo_exists = lambda: True
    review.autosave_commit = lambda: direct_review_save.direct_save_review(review)
    app._save_normalized_ppp = lambda *, strict=False: False
    app.save_pdic = lambda **_kw: pytest.fail("duplicate main writer")
    rearmed = []
    app.toggle_autosave = lambda: rearmed.append(True)
    main_pdic_persistence.autosave_tick(app, deps={"tk": tk})
    assert rearmed == [True]
    assert ("OpenCC不可用" in app.status_var.get()) is (not available)
    assert app._review_opencc_pending_page == (None if available else page)
    assert read_pdic(pdic_path(page))[0].word == "新詞"
    assert read_records(sidecar)["10,20"] == {
        "x": 10, "y": 20, "source_word": "新詞" if available else "",
        "text": "新词" if available else "新詞", "manual": False,
    }
    assert "_r3_simplified_source_bytes" not in review.__dict__
    # The main-window status wrapper must not hide the direct writer's warning.
    app.guard = lambda: True
    app.polygon_draw_var = Value(False)
    app._save_current_page_by_mode = lambda: (
        pdic_path(page) if direct_review_save.direct_save_review(review) else None
    )
    app.show_error = lambda *args: pytest.fail("main save failed: " + str(args))
    main_pdic_persistence.save_current_page(app, deps={})
    assert ("OpenCC不可用" in app.status_var.get()) is (not available)
    # A later explicit save can retry the conversion, clearing the warning.
    review._auto_simplified_value = lambda word: "新词"
    main_pdic_persistence.save_current_page(app, deps={})
    assert "OpenCC不可用" not in app.status_var.get()
    assert app._review_opencc_pending_page is None
    assert read_records(sidecar)["10,20"]["source_word"] == "新詞"
    assert read_records(sidecar)["10,20"]["text"] == "新词"
    from picture_capture.proofreading.transactions import _recovery_path
    assert not _recovery_path(page).exists()


def test_invalid_legacy_sidecar_is_replaceable_by_current_edit(tmp_path):
    page, sidecar, row, review = case(tmp_path)
    sidecar.write_bytes(b"not valid historical JSON")
    assert direct_review_save.direct_save_review(review)
    assert read_pdic(pdic_path(page))[0].word == "新詞"
    assert read_records(sidecar)["10,20"]["text"] == "新简体"
    assert not review._simplified_dirty_pages


@pytest.mark.parametrize("original", ["原詞", "新詞"])
def test_refresh_preserves_current_manual_input_before_key_callback(tmp_path, original):
    page, sidecar, row, review = case(
        tmp_path, original=original, shown="本次人工", source_word="過時來源",
    )
    records = read_records(sidecar)
    review._simplified_page_cache[page.stem] = records
    review._simplified_page_records = lambda stem: review._simplified_page_cache[stem]
    review._auto_simplified_value = lambda *_: pytest.fail("current human input must win")
    deps = SimpleNamespace(simplified_entry_key=lambda x, y: f"{x},{y}")
    # A visibility/word refresh can precede a deferred paste/IME callback.
    review_simplified_workflow._refresh_simplified_for_index(review, deps, 0)
    assert review.simplified_vars[0].get() == "本次人工"
    assert records["10,20"]["manual"] is True
    assert records["10,20"]["source_word"] == original
    assert direct_review_save.direct_save_review(review)
    assert read_pdic(pdic_path(page))[0].word == original
    assert read_records(sidecar)["10,20"]["text"] == "本次人工"

@pytest.mark.parametrize("shown", ["√", "本次人工"])
@pytest.mark.parametrize("available", [True, False])
def test_focusout_after_model_word_change_does_not_claim_old_placeholder(
    tmp_path, shown, available,
):
    from picture_capture.ui import review_page_lifecycle

    page, sidecar, row, review = case(
        tmp_path, old="原詞", original="新詞", shown=shown,
        actual="原詞", manual=False, source_word="原詞",
    )
    review._review_render_original_words = {id(row): "原詞"}
    row.word = "新詞"  # Main model changed before the old simplified box loses focus.
    records = read_records(sidecar)
    review._simplified_page_cache[page.stem] = records
    review._simplified_page_records = lambda stem: review._simplified_page_cache[stem]
    review._simplified_dirty_pages.clear()
    review.active_index = -1
    claims = []
    review.parent._claim_page_for_manual_edit = lambda: claims.append(True) or True
    review._auto_simplified_value = lambda _word: "新词" if available else None
    deps = SimpleNamespace(simplified_entry_key=lambda x, y: f"{x},{y}")
    human = shown != "√"
    assert review_page_lifecycle._has_unreported_simplified_input(review) is human
    review_simplified_workflow.on_simplified_key(review, deps, SimpleNamespace(), 0)
    assert bool(claims) is human
    assert review.simplified_manual_flags[0] is human
    assert direct_review_save.direct_save_review(review)
    assert read_pdic(pdic_path(page))[0].word == "新詞"
    assert read_records(sidecar)["10,20"] == {
        "x": 10, "y": 20, "source_word": "新詞" if human or available else "",
        "text": shown if human else ("新词" if available else "新詞"),
        "manual": human,
    }


@pytest.mark.parametrize("mode", ["both", "pdic", "sidecar"])
@pytest.mark.parametrize("foreign", [b"foreign revision", None])
def test_final_readback_detects_late_change_to_companion(tmp_path, monkeypatch, mode, foreign):
    if mode == "pdic":
        page, sidecar, row, review = case(
            tmp_path, actual="新简体", shown="新简体", source_word="新詞",
        )
        review._simplified_page_cache[page.stem] = read_records(sidecar)
    elif mode == "sidecar":
        page, sidecar, row, review = case(
            tmp_path, original="原詞", source_word="原詞",
        )
    else:
        page, sidecar, row, review = case(tmp_path)
    pdic = pdic_path(page)
    before = {pdic: pdic.read_bytes(), sidecar: sidecar.read_bytes()}
    old_word = row.word
    textboxes = review.vars[0].get(), review.simplified_vars[0].get()
    last = pdic if mode == "pdic" else sidecar
    target = sidecar if last == pdic else pdic
    actual_publish = direct_review_save._publish
    injected = []

    def race(path, content):
        actual_publish(path, content)
        if path == last and not injected:
            injected.append(path)
            actual_publish(target, foreign)

    monkeypatch.setattr(direct_review_save, "_publish", race)
    with pytest.raises(OSError, match="最终核对|部分写入"):
        direct_review_save.direct_save_review(review)
    assert injected == [last]
    assert direct_review_save._bytes_or_absent(target) == foreign
    assert last.read_bytes() == before[last]
    assert row.word == old_word
    assert (review.vars[0].get(), review.simplified_vars[0].get()) == textboxes
    assert not review.parent.status_var.get().startswith("校对保存成功")


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan"), None, "bad"])
@pytest.mark.parametrize("axis", ["x", "y"])
def test_bad_simplified_coordinate_does_not_erase_valid_records(tmp_path, bad, axis):
    import json
    from picture_capture.proofreading.simplified_review import parse_records_bytes

    page, sidecar, row, review = case(tmp_path)
    before = read_records(sidecar)["10,20"]
    unrelated = {"x": 30, "y": 40, "source_word": "保留", "text": "保留", "manual": True}
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    payload["entries"].extend([
        {"x": 5, "y": 6, axis: bad, "text": "bad"}, unrelated,
    ])
    sidecar.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    assert parse_records_bytes(sidecar.read_bytes()) == {
        "10,20": before, "30,40": unrelated,
    }
    assert read_records(sidecar)["30,40"] == unrelated
    assert direct_review_save.direct_save_review(review)
    assert read_records(sidecar)["30,40"] == unrelated
    assert read_records(sidecar)["10,20"]["text"] == "新简体"


@pytest.mark.parametrize("failure", ["apply", "reconcile", "manual", "candidate", "add", "fill", "row", None])
def test_direct_save_isolates_post_commit_failures(tmp_path, monkeypatch, failure):
    from picture_capture.proofreading import main_editor_sync

    page, sidecar, row, review = case(tmp_path)
    app = review.parent
    events = []

    def observe(name):
        events.append(name)
        if name == failure:
            raise OSError("injected post-commit failure")

    actual_apply = direct_review_save.apply_record

    def apply(*args):
        observe("apply")
        actual_apply(*args)

    monkeypatch.setattr(direct_review_save, "apply_record", apply)
    monkeypatch.setattr(main_editor_sync, "reconcile_main_editors_after_review",
                        lambda *args: observe("reconcile"))
    app._flush_pending_manual_override = lambda: observe("manual")
    app._flush_proofreading_candidate_evidence = lambda: observe("candidate")
    app._flush_proofreading_add_evidence = lambda: observe("add")
    app._refresh_word_fill_check_from_line_count = lambda *a, **kw: observe("fill")
    app._update_page_row = lambda *a: observe("row")
    assert direct_review_save.direct_save_review(review)
    expected = ["apply", "reconcile", "manual"]
    if failure != "manual":
        expected.extend(["candidate", "add"])
    expected.extend(["fill", "row"])
    assert events == expected
    assert read_pdic(pdic_path(page))[0].word == row.word == "新詞"
    assert read_records(sidecar)["10,20"]["text"] == "新简体"
    assert ("附属界面或状态未刷新" in app.status_var.get()) is (failure is not None)


def test_first_failed_row_update_does_not_skip_second_row(monkeypatch):
    events = []
    def apply(review, index, original, record):
        events.append(index)
        if index == 0:
            raise RuntimeError("row destroyed")
    monkeypatch.setattr(direct_review_save, "apply_record", apply)
    app = SimpleNamespace(_last_pdic_write_changed=False)
    review = SimpleNamespace(parent=app)
    assert direct_review_save._finish_review_side_effects(
        review, [(0, "a", {}), (1, "b", {})], [],
        lambda *_: events.append("reconcile"),
    )
    assert events == [0, 1, "reconcile"]


@pytest.mark.parametrize("opencc", [False, True])
@pytest.mark.parametrize("mode", ["auto", "explicit"])
def test_main_save_wrappers_preserve_page_owned_auxiliary_warnings(tmp_path, opencc, mode):
    from picture_capture.proofreading.save_notices import add_review_save_warning, AUXILIARY_WARNING, EVIDENCE_WARNING
    from picture_capture.ui import main_pdic_persistence
    import tkinter as tk

    page, sidecar, row, review = case(tmp_path)
    app = review.parent
    app.autosave_job = "scheduled"
    app.autosave_var = Value(True)
    app._batch_active = False
    app.review_window = review
    review.winfo_exists = lambda: True
    app._save_normalized_ppp = lambda *, strict=False: False
    app.save_pdic = lambda **_kw: pytest.fail("duplicate writer")
    app.toggle_autosave = lambda: None
    app.guard = lambda: True
    app.polygon_draw_var = Value(False)
    app.show_error = lambda *args: pytest.fail(str(args))
    app._flush_proofreading_candidate_evidence = lambda: (_ for _ in ()).throw(OSError("injected"))
    def save():
        direct_review_save.direct_save_review(review)
        add_review_save_warning(app, EVIDENCE_WARNING)
        app._review_opencc_pending_page = page if opencc else None
        return True
    review.autosave_commit = save
    app._save_current_page_by_mode = lambda: pdic_path(page) if save() else None
    if mode == "auto":
        main_pdic_persistence.autosave_tick(app, deps={"tk": tk})
    else:
        main_pdic_persistence.save_current_page(app, deps={})
    notice = app.status_var.get()
    assert AUXILIARY_WARNING in notice and EVIDENCE_WARNING in notice
    assert ("OpenCC不可用" in notice) is opencc


def test_pending_manual_choice_refuses_wrong_page_before_pdic_publication(tmp_path):
    page, sidecar, row, review = case(tmp_path)
    app = review.parent
    manual = tmp_path / "manual.json"
    app._pending_manual_override_path = manual
    app._pending_manual_override_payload = {"page": "other", "version": 1, "overrides": {}}
    app._pending_manual_override_origin = (manual.resolve(), None)
    before = pdic_path(page).read_bytes(), sidecar.read_bytes()
    with pytest.raises(RuntimeError, match="归属"):
        direct_review_save.direct_save_review(review)
    assert (pdic_path(page).read_bytes(), sidecar.read_bytes()) == before
    assert row.word == "原詞" and app._pending_manual_override_payload["page"] == "other"


def test_pending_manual_failure_refuses_commit_and_allows_checked_retry(tmp_path, monkeypatch):
    from picture_capture.ui import review_page_lifecycle, review_selection_workflow, review_transaction_actions
    import json

    page, sidecar, row, review = case(tmp_path)
    app = review.parent
    manual = tmp_path / "manual.json"
    payload = {"page": page.stem, "version": 1, "overrides": {}}
    app._pending_manual_override_path = manual
    app._pending_manual_override_payload = payload
    app._pending_manual_override_origin = (manual.resolve(), None)
    calls = []
    review._review_evidence_before_save = lambda: []
    review._review_evidence_after_save = lambda before: calls.append("evidence") or False
    review._stored_review_zoom_percent = lambda: 100
    monkeypatch.setattr(review_transaction_actions, "invalidate_review_history", lambda *_: None)
    def fail():
        raise OSError("injected manual failure")
    app._flush_pending_manual_override = fail
    assert review_page_lifecycle._commit_current_review(review) is False
    assert review._r3_autosave_unconfirmed
    assert app._pending_manual_override_payload is payload
    assert not manual.exists()
    assert read_pdic(pdic_path(page))[0].word == "新詞"
    assert "人工选择记录未确认" in app.status_var.get()
    assert calls == []
    app._flush_pending_manual_override = lambda: review_selection_workflow._flush_pending_manual_override(
        app, SimpleNamespace(json=json),
    )
    assert review_page_lifecycle._commit_current_review(review) is True
    assert not review._r3_autosave_unconfirmed
    assert app._pending_manual_override_payload is None
    assert json.loads(manual.read_text(encoding="utf-8")) == payload
    assert calls == ["evidence"]


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("target", ["pdic", "simplified"])
@pytest.mark.parametrize("after", [False, True])
def test_direct_save_interruption_rolls_back_attempted_pair(tmp_path, monkeypatch, error, target, after):
    page, sidecar, row, review = case(tmp_path)
    pdic = pdic_path(page)
    before = {p: p.read_bytes() for p in (pdic, sidecar)}
    interrupted = pdic if target == "pdic" else sidecar
    publish = direct_review_save._publish

    def inject(path, data):
        if path == interrupted and data != before[path]:
            if after:
                publish(path, data)
            raise error("synthetic interruption")
        publish(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(direct_review_save, "_publish", inject)
        with pytest.raises(error, match="synthetic interruption"):
            direct_review_save.direct_save_review(review)
    assert {p: p.read_bytes() for p in before} == before
    assert row.word == "原詞" and review.vars[0].get() == "新詞"
    assert review.simplified_vars[0].get() == "新简体"
    # The same live editor can immediately retry without reopening the project.
    assert direct_review_save.direct_save_review(review)
    assert read_pdic(pdic)[0].word == "新詞"
    assert read_records(sidecar)["10,20"]["text"] == "新简体"


@pytest.mark.parametrize("foreign", [False, True])
def test_interrupted_save_retains_original_exception_on_incomplete_rollback(tmp_path, monkeypatch, foreign):
    page, sidecar, row, review = case(tmp_path)
    pdic = pdic_path(page)
    old = pdic.read_bytes()
    old_sidecar = sidecar.read_bytes()
    publish = direct_review_save._publish

    def inject(path, data):
        if path == sidecar:
            if foreign:
                pdic.write_bytes(b"foreign revision")
            raise KeyboardInterrupt("synthetic interruption")
        if data == old:
            raise OSError("rollback denied")
        publish(path, data)

    monkeypatch.setattr(direct_review_save, "_publish", inject)
    with pytest.raises(KeyboardInterrupt, match="synthetic interruption") as exc:
        direct_review_save.direct_save_review(review)
    assert any("部分写入" in note for note in getattr(exc.value, "__notes__", ()))
    if foreign:
        assert pdic.read_bytes() == b"foreign revision"
    else:
        assert read_pdic(pdic)[0].word == "新詞"
    assert sidecar.read_bytes() == old_sidecar
    assert row.word == "原詞" and review.vars[0].get() == "新詞"


@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError])
def test_interrupted_first_pdic_creation_restores_absence(tmp_path, monkeypatch, error):
    page, sidecar, row, review = case(tmp_path)
    pdic = pdic_path(page)
    pdic.unlink()
    old_sidecar = sidecar.read_bytes()
    publish = direct_review_save._publish

    def inject(path, data):
        if path == sidecar:
            raise error("synthetic interruption")
        publish(path, data)

    monkeypatch.setattr(direct_review_save, "_publish", inject)
    with pytest.raises(error, match="synthetic interruption"):
        direct_review_save.direct_save_review(review)
    assert not pdic.exists() and sidecar.read_bytes() == old_sidecar
    assert row.word == "原詞" and review.vars[0].get() == "新詞"


def test_active_deferred_candidate_rejects_external_pdic_before_review_save(tmp_path):
    page, sidecar, row, review = case(tmp_path)
    app = review.parent
    path = pdic_path(page)
    manual = tmp_path / "manual.json"
    app._pending_manual_override_path = manual
    payload = {"page": page.stem, "version": 1, "overrides": {}}
    app._pending_manual_override_payload = payload
    app._pending_manual_override_origin = (manual.resolve(), None)
    snapshot = (page, [row], 100, app.pages_tuple(), 0)
    origin = (page, path.read_bytes())
    app._deferred_save_snapshot = snapshot
    app._deferred_save_pdic_origin = origin
    write_pdic(path, [Entry("external edit", 10, 20)], 100, app.pages_tuple())
    foreign = path.read_bytes()
    simplified_before = sidecar.read_bytes()

    with pytest.raises(RuntimeError, match="PDIC 来源"):
        direct_review_save.direct_save_review(review)
    assert path.read_bytes() == foreign and sidecar.read_bytes() == simplified_before
    assert not manual.exists()
    assert row.word == "原詞" and review.vars[0].get() == "新詞"
    assert review.simplified_vars[0].get() == "新简体"
    assert app._deferred_save_snapshot is snapshot
    assert app._deferred_save_pdic_origin is origin
    assert app._pending_manual_override_payload is payload


def test_active_deferred_candidate_with_unchanged_pdic_allows_review_save(tmp_path):
    from picture_capture.ui import review_selection_workflow

    page, sidecar, row, review = case(tmp_path)
    app = review.parent
    path = pdic_path(page)
    manual = tmp_path / "manual.json"
    app._pending_manual_override_path = manual
    app._pending_manual_override_payload = {
        "page": page.stem, "version": 1, "overrides": {},
    }
    app._pending_manual_override_origin = (manual.resolve(), None)
    app._deferred_save_snapshot = (page, [row], 100, app.pages_tuple(), 0)
    app._deferred_save_pdic_origin = (page, path.read_bytes())
    app._flush_pending_manual_override = lambda: review_selection_workflow._flush_pending_manual_override(
        app, SimpleNamespace(json=__import__("json")),
    )

    assert direct_review_save.direct_save_review(review)
    assert read_pdic(path)[0].word == "新詞"
    assert read_records(sidecar)["10,20"]["text"] == "新简体"
    assert manual.is_file() and app._pending_manual_override_payload is None
    assert app._deferred_save_snapshot is None


@pytest.mark.parametrize("stop_after", [1, 2])
def test_direct_pair_recovers_after_real_process_exit(tmp_path, stop_after):
    import subprocess
    import sys

    from picture_capture.proofreading.transactions import (
        _marker_present, _recovery_path, recover_pending_for_page,
    )

    script = """
import os, runpy, sys
from pathlib import Path
from picture_capture.proofreading import direct_review_save as writer
namespace = runpy.run_path(sys.argv[1])
root = Path(sys.argv[2])
page, sidecar, _, review = namespace["case"](root)
(root / "pdic-before").write_bytes(namespace["pdic_path"](page).read_bytes())
(root / "simplified-before").write_bytes(sidecar.read_bytes())
publish = writer._publish
remaining = int(sys.argv[3])
def stop_after_target(path, data):
    global remaining
    publish(path, data)
    remaining -= 1
    if remaining == 0:
        os._exit(73)
writer._publish = stop_after_target
writer.direct_save_review(review)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(Path(__file__).resolve()),
         str(tmp_path), str(stop_after)],
        capture_output=True, timeout=30,
    )
    assert result.returncode == 73, result.stderr.decode(errors="replace")
    page = tmp_path / "test.png"
    sidecar = simplified_review_path_for_image(page)
    marker = _recovery_path(page)
    assert _marker_present(marker)
    assert recover_pending_for_page(page)
    assert not _marker_present(marker)
    if stop_after == 1:
        assert pdic_path(page).read_bytes() == (tmp_path / "pdic-before").read_bytes()
        assert sidecar.read_bytes() == (tmp_path / "simplified-before").read_bytes()
    else:
        assert read_pdic(pdic_path(page))[0].word == "新詞"
        assert read_records(sidecar)["10,20"]["text"] == "新简体"


def test_recovery_will_not_rollback_active_direct_writer(tmp_path, monkeypatch):
    from picture_capture.proofreading.transactions import recover_pending_for_page

    page, sidecar, _, review = case(tmp_path)
    publish = direct_review_save._publish
    observations = []

    def attempt_recovery(path, data):
        publish(path, data)
        if path == pdic_path(page):
            observations.append(recover_pending_for_page(page))

    monkeypatch.setattr(direct_review_save, "_publish", attempt_recovery)
    assert direct_review_save.direct_save_review(review)
    assert observations == [False]
    assert read_pdic(pdic_path(page))[0].word == "新詞"
    assert read_records(sidecar)["10,20"]["text"] == "新简体"


def _shared_marker(tmp_path):
    page, path, row, review = case(tmp_path, shown="旧简体")
    other = Entry("同位", 10, 20)
    review.parent.entries.append(other)
    review.row_entries.append(other)
    review.vars.append(Value("同位"))
    review.simplified_vars.append(Value("√"))
    review.simplified_manual_flags.append(False)
    review.simplified_actual_values.append("同位")
    return page, path, other, review


@pytest.mark.parametrize("delete", [False, True])
def test_shared_xy_preserves_existing_manual_text(tmp_path, delete):
    page, path, other, review = _shared_marker(tmp_path)
    before = path.read_bytes()
    assert direct_review_save.direct_save_review(review, delete_entry=other if delete else None)
    assert path.read_bytes() == before
    assert read_pdic(pdic_path(page))[0].word == "新詞"


@pytest.mark.parametrize("staged", [False, True])
def test_shared_xy_refuses_only_ambiguous_new_input(tmp_path, staged):
    page, path, other, review = _shared_marker(tmp_path)
    before = pdic_path(page).read_bytes(), path.read_bytes()
    review.simplified_vars[0].set("人工")
    if staged:
        review.simplified_actual_values[0] = "人工"
        review._simplified_page_cache[page.stem] = {
            "10,20": dict(read_records(path)["10,20"], source_word="新詞", text="人工")
        }
    with pytest.raises(RuntimeError, match="坐标"):
        direct_review_save.direct_save_review(review)
    assert before == (pdic_path(page).read_bytes(), path.read_bytes())
    assert review.simplified_vars[0].get() == "人工"
    assert page.stem in review._simplified_dirty_pages


def test_direct_save_keeps_duplicate_disk_rows_while_editing_other_key(tmp_path):
    import json
    page, path, row, review = case(tmp_path)
    payload = json.loads(path.read_bytes())
    duplicates = [dict(payload["entries"][0], x=x, text=t) for x, t in [(4, "甲"), ("04", "乙")]]
    payload["entries"].extend(duplicates)
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert direct_review_save.direct_save_review(review)
    entries = json.loads(path.read_bytes())["entries"]
    assert [item for item in entries if int(item["x"]) == 4] == duplicates
    assert read_records(path)["10,20"]["text"] == "新简体"


@pytest.mark.parametrize("late", ["none", "simplified", "replacement", "original"])
def test_committed_delete_repaints_only_the_exact_surviving_editors(tmp_path, late):
    from picture_capture.ui.review_entry_actions import delete_review_entry
    from picture_capture.ui.review_workspace_workflow import render_rows

    page, sidecar, row, review = case(tmp_path)
    app = review.parent
    other = Entry("待删除", 30, 40)
    app.entries.append(other)
    review.row_entries.append(other)
    review.vars.append(Value("修改后删除"))
    review.simplified_vars.append(Value("√"))
    review.simplified_actual_values.append(other.word)
    review.simplified_manual_flags.append(False)
    review._review_render_original_words = {id(e): e.word for e in app.entries}
    app._claim_page_for_manual_edit = lambda: True
    app.clear_review_entry_highlight = app.redraw = lambda: None
    app._ordered_entries_reading_order = lambda: list(app.entries)
    review._request_render_rows = lambda **kw: None
    review._capture_simplified_edits = lambda *_: pytest.fail("obsolete capture")
    class Cleared(Exception):
        pass
    def after_clear():
        raise Cleared()
    review.rows = SimpleNamespace(winfo_children=after_clear)
    deps = SimpleNamespace(read_pdic=read_pdic, pdic_path=pdic_path, tk=None,
                           _entry_font_spec=None, _review_editor_font_size=None,
                           resolve_content_font_family=None, _focused_review_is_single_character=None,
                           simplified_entry_key=None)
    assert delete_review_entry(review, deps, 1) == "break"
    assert app.entries == [row]
    assert [e.word for e in read_pdic(pdic_path(page))] == ["新詞"]
    assert read_records(sidecar)["10,20"]["text"] == "新简体"
    if late == "replacement":
        app.entries[:] = [Entry(row.word, row.x, row.y)]
    if late == "simplified":
        review.simplified_vars[0].set("刚输入")
    if late == "original":
        review.vars[0].set("刚输入")
    if late in ("none", "original"):
        with pytest.raises(Cleared):
            render_rows(review, deps, [object()])
    else:
        render_rows(review, deps, [object()])
        assert len(review.vars) == 2


@pytest.mark.parametrize("during_publication", ["unchanged", "new_input", "new_widget", "already_equal"])
def test_direct_save_preserves_main_editor_revision_during_publication(tmp_path, monkeypatch, during_publication):
    from picture_capture.proofreading.save_notices import MAIN_EDITOR_PENDING_WARNING

    page, sidecar, row, review = case(tmp_path, original="啁𠯩")
    app = review.parent

    class Editor:
        def __init__(self, value):
            self.value = value
        def get(self):
            return self.value
        def delete(self, *_):
            self.value = ""
        def insert(self, _, value):
            self.value = value

    editor = Editor(row.word)
    app.entry_editor_bindings = [(editor, row)]
    native_publish = direct_review_save._publish

    def publish(path, content):
        native_publish(path, content)
        if path != pdic_path(page):
            return
        if during_publication == "new_input":
            editor.value = "新增𠯩"
        elif during_publication == "new_widget":
            app.entry_editor_bindings = [(Editor("新编辑框𠯩"), row)]
        elif during_publication == "already_equal":
            editor.value = "啁𠯩"

    monkeypatch.setattr(direct_review_save, "_publish", publish)
    assert direct_review_save.direct_save_review(review) is True
    assert read_pdic(pdic_path(page))[0].word == "啁𠯩"
    assert row.word == "啁𠯩"
    current_editor = app.entry_editor_bindings[0][0]
    expected = {"unchanged": "啁𠯩", "new_input": "新增𠯩",
                "new_widget": "新编辑框𠯩", "already_equal": "啁𠯩"}
    assert current_editor.get() == expected[during_publication]
    assert (MAIN_EDITOR_PENDING_WARNING in app.status_var.get()) == (
        during_publication in {"new_input", "new_widget"}
    )


@pytest.mark.parametrize("word,manual", [
    ("啁𠯩", "𨤆𠯩"),
    ("𠯩\U000e0100", "𠯩\U000e0100"),
    ("啁�？𠯩", "原�?𨤆"),
])
def test_witnessed_rare_cjk_edits_roundtrip_without_global_replacement(tmp_path, word, manual):
    from picture_capture.ui.unicode_nonbmp_input import TextSnapshot, plan_non_bmp_repair
    # Only the inserted native span is repaired; literal pre-existing
    # replacement characters, question marks and IVS remain untouched.
    native = "𠯩"
    initial = word + "末"
    before = TextSnapshot(initial, len(word))
    damaged = TextSnapshot(word + "�末", len(word) + 1)
    repaired = plan_non_bmp_repair(damaged, native, before)
    assert repaired is not None
    expected = word + native + "末"
    assert repaired.text == expected
    page, sidecar, row, review = case(tmp_path, original=repaired.text, shown=manual)
    assert direct_review_save.direct_save_review(review)
    saved = read_pdic(pdic_path(page))
    assert [(e.word,e.x,e.y) for e in saved] == [(expected,10,20)]
    assert row.word == review.vars[0].get() == expected
    assert read_records(sidecar)["10,20"] == {
        "x":10,"y":20,"source_word":expected,"text":manual,"manual":True,
    }
    persisted = pdic_path(page).read_bytes(), sidecar.read_bytes()
    assert expected.encode("utf-8") in persisted[0]
    assert direct_review_save.direct_save_review(review)
    assert (pdic_path(page).read_bytes(), sidecar.read_bytes()) == persisted


def test_rare_cjk_pair_write_failure_preserves_input_and_retries_exactly(tmp_path, monkeypatch):
    from picture_capture.proofreading.transactions import _recovery_path
    original, simplified = "啁𠯩\U000e0100", "𨤆�"
    page, sidecar, row, review = case(tmp_path, original=original, shown=simplified)
    prior = pdic_path(page).read_bytes(), sidecar.read_bytes()
    native_publish = direct_review_save._publish
    def fail_second(path, payload):
        if path == sidecar:
            raise OSError("synthetic rare CJK write failure")
        return native_publish(path,payload)
    monkeypatch.setattr(direct_review_save,"_publish",fail_second)
    with pytest.raises(OSError,match="synthetic rare CJK"):
        direct_review_save.direct_save_review(review)
    assert (pdic_path(page).read_bytes(),sidecar.read_bytes()) == prior
    assert row.word == "原詞"
    assert review.vars[0].get() == original and review.simplified_vars[0].get() == simplified
    assert not _recovery_path(page).exists()
    monkeypatch.setattr(direct_review_save,"_publish",native_publish)
    assert direct_review_save.direct_save_review(review)
    assert read_pdic(pdic_path(page))[0].word == original
    assert read_records(sidecar)["10,20"]["text"] == simplified
    assert not _recovery_path(page).exists()


@pytest.mark.parametrize("field", ["original", "simplified"])
def test_unpaired_surrogate_is_not_silently_published(tmp_path, field):
    page, sidecar, row, review = case(tmp_path, original="啁𠯩", shown="𨤆")
    prior = pdic_path(page).read_bytes(), sidecar.read_bytes()
    variable = review.vars[0] if field == "original" else review.simplified_vars[0]
    malformed = "啁\ud842"
    variable.set(malformed)
    with pytest.raises(UnicodeEncodeError):
        direct_review_save.direct_save_review(review)
    assert (pdic_path(page).read_bytes(),sidecar.read_bytes()) == prior
    assert row.word == "原詞" and variable.get() == malformed
