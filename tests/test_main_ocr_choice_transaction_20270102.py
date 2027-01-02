"""Actual Main OCR menu choices must preserve human text and paired records."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("scenario", ["repeat", "overflow", "nonfinite", "issues",
    "review-repeat", "review-dirty", "review-other", "main-dirty", "stale", "duplicate",
    "foreign-manual", "foreign-pdic", "main-write-failure", "review-write-failure",
    "manual-failure", "review-manual-failure", "manual-after-replace", "canonical",
    "main-after-replace", "review-after-replace", "race-pdic", "race-manual",
    "main-other", "review-equal", "stale-candidate", "retry-dirty", "missing-owner-exact",
    "ambiguous-owner", "review-simplified", "review-simplified-failure",
    "deferred-old", "race-after-pdic", "race-after-manual", "reopen-repeat", "reopen-issues", "review-reopen-repeat", "stale-redraw",
    *[name + "-redraw-after-action" for name in ("review-repeat", "review-other",
        "review-write-failure", "review-manual-failure", "review-after-replace",
        "review-equal", "retry-dirty", "review-simplified", "review-simplified-failure",
        "review-reopen-repeat")],
    "typed-first-focus", "typed-repeat-focus", "typed-explicit", "review-typed-first",
    "review-typed-repeat", "typed-coalesce", "review-typed-coalesce", "typed-foreign",
    "typed-sidecar-failure", "review-typed-sidecar-failure", "typed-pdic-failure",
    "typed-sidecar-newer", "typed-sidecar-after-replace", "typed-deferred", "typed-reopen",
    "typed-other-menu", "review-typed-other-menu",
    *[f"review-typed-appearance-{mode}-{action}" for mode in ("edit", "conflict")
      for action in ("zoom", "zoom-text", "reset", "line", "padding", "regular", "single")],
    "review-typed-appearance-main-zoom", "review-typed-appearance-first-zoom"])
def test_native_choice_transaction(tmp_path, scenario):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
        "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), scenario],
                            env=env, capture_output=True, text=True, timeout=90)
    if result.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(result.stderr.strip())
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise(home, scenario):
    import json
    from time import monotonic, sleep
    import tkinter as tk
    from unittest.mock import patch
    from PIL import Image, ImageDraw
    from picture_capture import __version__, app as app_module
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, write_pdic, read_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path, ocr_cache_root
    from picture_capture.ui import review_selection_workflow as selection
    from picture_capture.proofreading import direct_review_save

    force_redraw = scenario.endswith("-redraw-after-action")
    if force_redraw:
        scenario = scenario.removesuffix("-redraw-after-action")

    root = home / "dictionary"
    root.mkdir()
    ensure_project_storage(root, __version__)
    pages = [root / "001.png", root / "002.png"]
    old_word, chosen, second = "啁𠯩", "甲𠯩", "乙𠯩"
    if scenario == "canonical":
        chosen = "甲#𠯩"
    persisted = chosen.replace("#", "＃")
    originals = [(old_word, 80, 76), ("第二", 85, 182)]
    candidate = {"candidate_id": "c0", "source_x": 80, "source_y": 76,
                 "word": old_word, "selected": True, "final_engine": "paddle", "confidence": .8,
                 "issue_types": [], "paddle": {"lemma": old_word, "confidence": .8},
                 "tesseract": {"lemma": chosen, "confidence": .9},
                 "lens": {"lemma": second, "confidence": .92}}
    if scenario == "overflow":
        candidate["tesseract"]["confidence"] = 10**400
    if scenario == "nonfinite":
        candidate["tesseract"]["confidence"] = float("nan")
        candidate["tesseract"]["score"] = "inf"
    if scenario in ("issues", "reopen-issues"):
        candidate["issue_types"] = 5
    if scenario == "ambiguous-owner":
        candidate["source_y"] = 80
    for page in pages:
        with Image.new("RGB", (640, 460), "white") as image:
            draw = ImageDraw.Draw(image)
            for y in (75, 180):
                draw.rectangle((70, y, 210, y+12), fill="black")
            image.save(page)
        assert write_pdic(pdic_path(page), [Entry(*row) for row in originals],
                          640, (page.stem, "@", "@"))
    cache = ocr_cache_root(root) / "001.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    final_entries = [{"candidate_id": "c0" if scenario not in ("missing-owner-exact", "ambiguous-owner") else "",
                      "x": 80, "y": 76, "word": old_word, "confidence": .8, "ocr_source": "paddle"}]
    candidates = [candidate]
    if "other-menu" in scenario:
        candidates.append({"candidate_id": "c1", "source_x": 85, "source_y": 182,
                           "word": "第二", "selected": True, "final_engine": "paddle",
                           "confidence": .8, "issue_types": []})
        final_entries.append({"candidate_id": "c1", "x": 85, "y": 182, "word": "第二",
                              "confidence": .8, "ocr_source": "paddle"})
    cache.write_text(json.dumps({"signature": "same-revision",
        "final_entries": final_entries, "review_candidates": candidates},
        ensure_ascii=False), encoding="utf8")
    source = {p: p.read_bytes() for p in [*pages, cache]}
    AppSettings(columns=1, column_width=500, review_network_lookup_enabled=False,
                review_main_show_ocr_choices=True).to_json(settings_path(root))
    try:
        app = build_application().PictureCaptureApp()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and "display" in str(exc).lower():
            print(exc, file=sys.stderr)
            return 77
        raise
    errors = []
    app.report_callback_exception = lambda *args: errors.append(str(args[1]))
    app.show_error = lambda title, err: errors.append(str(err))

    def wait(predicate):
        until = monotonic() + 12
        while monotonic() < until:
            app.update()
            if predicate():
                return
            sleep(.01)
        raise AssertionError((app.status_var.get(), errors))

    def bound():
        matches = [(w, e) for w, e in app.entry_editor_bindings
                   if (e.x, e.y) == (80, 76) and w.winfo_exists()]
        assert len(matches) == 1, matches
        return matches[0]

    def visible_word():
        # After Review processing Tk may replace a canvas Entry. Observe
        # the current unique physical row, but require the same model
        # identity; a redraw must not hide a wrong-row replacement.
        live_editor, live_entry = bound()
        assert live_entry is entry
        return live_editor.get()

    def actual_menu(editor, entry, cand):
        button = next((w for w in app._entry_visuals[id(entry)]["widgets"]
                       if isinstance(w, tk.Menubutton)), None)
        if button is None:
            button = app._create_main_ocr_menu(entry, editor, cand)
        assert button is not None
        return button.nametowidget(button.cget("menu"))

    def current_choice_menu():
        # A real user can only choose the currently displayed widget. A
        # Review preview can schedule a Main repaint on the Tk event loop.
        # Re-acquire the visible row after processing that loop, rather than
        # calling a stale control which the app is supposed to refuse.
        current_editor, current_entry = bound()
        current_candidate = app._candidate_for_entry(current_entry)
        assert current_candidate is not None
        return current_editor, current_entry, current_candidate, actual_menu(
            current_editor, current_entry, current_candidate)

    def disk(page=pages[0]):
        return [(e.word, e.x, e.y) for e in read_pdic(pdic_path(page))]

    def manual():
        path = app._manual_selection_path()
        return json.loads(path.read_text(encoding="utf8"))["overrides"]["c0"] if path.exists() else None

    def invoke(menu, index=1):
        previous_editor = bound()[0] if force_redraw else None
        menu.invoke(index)
        if force_redraw:
            # Deliver the actual canvas repaint on the event loop before
            # observing the result, independent of platform timing.
            app.after_idle(app.redraw)
        app.update()
        if force_redraw:
            assert not previous_editor.winfo_exists()
            assert bound()[0] is not previous_editor

    def assert_saved(expected, other="第二"):
        assert disk() == [(expected, 80, 76), (other, 85, 182)], (disk(), app.status_var.get())
        assert entry.word == visible_word() == cand["word"] == expected
        assert app._candidate_for_entry(entry) is cand
        other_rows = [(w, e) for w, e in app.entry_editor_bindings
                      if (e.x, e.y) == (85, 182) and w.winfo_exists()]
        assert len(other_rows) == 1
        other_editor, other_entry = other_rows[0]
        assert other_entry.word == other_editor.get() == other
        if review is not None and review.winfo_exists():
            assert [(row.word, var.get(), row.x, row.y)
                    for row, var in zip(review.row_entries, review.vars)] == [
                        (expected, expected, 80, 76), (other, other, 85, 182)]

        assert manual()["word"] == expected
        assert (entry.x, entry.y) == (80, 76)
        assert not errors, (errors, app.status_var.get())

    def assert_old():
        assert disk() == originals
        assert entry.word == cand["word"] == old_word
        assert manual() is None
        assert not errors, (errors, app.status_var.get())

    review = None
    try:
        app._load_project(root)
        wait(lambda: app.current_page == pages[0] and not app._ui_worker_key_active("project-load")
             and len(app.entry_editor_bindings) == 2)
        app.autosave_var.set(False)
        app.toggle_autosave()
        if scenario.startswith("review") or scenario == "retry-dirty":
            app.open_review()
            wait(lambda: app.review_window is not None and len(app.review_window.editors) == 2)
            review = app.review_window
        editor, entry = bound()
        cand = app._candidate_for_entry(entry)
        assert cand is not None
        menu = actual_menu(editor, entry, cand)
        if "other-menu" in scenario:
            if review is not None:
                review.vars[1].set("第二人工𠯩")
                app.update()
            else:
                other_editor = next(w for w, e in app.entry_editor_bindings if e.x == 85)
                other_editor.insert("end", "人工𠯩")
            editor, entry, cand, menu = current_choice_menu()
            invoke(menu)
            assert_saved(persisted, "第二人工𠯩")
            records = json.loads(app._manual_selection_path().read_text(encoding="utf8"))["overrides"]
            assert records["c0"]["engine"] == "tesseract"
            assert records["c1"] == {"word": "第二人工𠯩", "selected": True, "engine": "manual"}
            assert all(p.read_bytes() == data for p, data in source.items())
            return 0
        if scenario.startswith("typed-") or scenario.startswith("review-typed-"):
            fresh = scenario in ("typed-first-focus", "review-typed-first", "review-typed-appearance-first-zoom")
            if not fresh:
                invoke(menu)
                assert_saved(persisted)
            if scenario.startswith("review-typed-appearance-"):
                wait(lambda: getattr(review, "_review_render_cancel", None) is None)
            before = disk()
            manual_path = app._manual_selection_path()
            before_manual = manual_path.read_bytes() if manual_path.exists() else None
            if scenario == "typed-foreign":
                foreign = json.dumps({"page": "001", "version": 1, "overrides": {
                    "c0": {"word": "外部", "selected": True, "engine": "manual", "unknown": 1}
                }}).encode()
                manual_path.write_bytes(foreign)
                before_manual = foreign
            def type_word(word):
                if review is not None:
                    review.vars[0].set(word)
                else:
                    live_editor, _ = bound()
                    live_editor.delete(0, "end")
                    live_editor.insert(0, word)
                    if scenario in ("typed-first-focus", "typed-repeat-focus", "typed-coalesce"):
                        live_editor.event_generate("<FocusOut>")
                # Explicit Save cases deliberately do not deliver FocusOut.
            if scenario == "review-typed-appearance-main-zoom":
                live_editor, _ = bound()
                live_editor.delete(0, "end")
                live_editor.insert(0, "人工𠯩")
            else:
                type_word("人工𠯩")
            if "coalesce" in scenario:
                type_word("最终𠯩")
            expected = "最终𠯩" if "coalesce" in scenario else "人工𠯩"
            if scenario.startswith("review-typed-appearance-"):
                mode, action = scenario.removeprefix("review-typed-appearance-").split("-", 1)

                def appearance():
                    if action == "zoom":
                        review.change_review_zoom(1.10)
                    elif action == "zoom-text":
                        review.review_zoom_var.set("120%")
                        review.apply_review_zoom_text()
                    elif action == "reset":
                        review.reset_review_zoom()
                    else:
                        source, variable, job, apply = {
                            "line": ("line_height", "review_line_height_px_var",
                                     "_review_line_height_apply_job", "_apply_review_line_height_setting"),
                            "padding": ("row_padding", "review_row_padding_px_var",
                                        "_review_row_padding_apply_job", "_apply_review_row_padding_setting"),
                            "regular": ("regular_crop_height", "review_regular_crop_height_px_var",
                                        "_review_regular_crop_height_apply_job", "_apply_review_regular_crop_height_setting"),
                            "single": ("single_cjk_height", "review_single_cjk_line_height_px_var",
                                       "_review_single_cjk_height_apply_job", "_apply_review_single_cjk_height_setting"),
                        }[action]
                        getattr(review, variable).set("23")
                        timer = getattr(review, job)
                        if timer is not None:
                            review.after_cancel(timer)
                            setattr(review, job, None)
                        review._review_height_edit_source[source] = "pixel"
                        getattr(review, apply)()

                if mode == "conflict":
                    live_editor, _ = bound()
                    live_editor.delete(0, "end")
                    live_editor.insert(0, "主界面𠯩")
                    assert live_editor.get() == "主界面𠯩" and review.vars[0].get() == expected
                    settings_before = settings_path(root).read_bytes()
                    old_zoom = review.review_zoom
                    old_review_editor = review.editors[0]
                    appearance()
                    # Refuse only the unsafe repaint, not the operator's
                    # text; no layout/settings write before conflict check.
                    assert live_editor.winfo_exists() and old_review_editor.winfo_exists()
                    assert live_editor.get() == "主界面𠯩"
                    assert review.vars[0].get() == expected
                    assert disk() == before and entry.word == before[0][0]
                    assert manual_path.read_bytes() == before_manual
                    assert settings_path(root).read_bytes() == settings_before
                    assert review.review_zoom == old_zoom
                    assert "暂缓" in app.status_var.get() and "同时修改" in app.status_var.get()
                    # Explicitly resolve both buffers to the same word, then
                    # retry the very same appearance action and normal save.
                    live_editor.delete(0, "end")
                    live_editor.insert(0, expected)
                prior_render = getattr(review, "_review_render_cancel", None)
                appearance()
                assert (getattr(review, "_review_render_cancel", None) is not None
                        and review._review_render_cancel is not prior_render)
                wait(lambda: getattr(review, "_review_render_cancel", None) is None
                     and len(review.editors) == 2 and review.vars[0].get() == expected)
                assert visible_word() == expected and entry.word == expected
                # The setting can stage model text, but must not publish
                # either file ahead of the explicit canonical Save below.
                assert disk() == before
                assert (manual_path.read_bytes() if manual_path.exists() else None) == before_manual
            assert disk() == before
            assert (manual_path.read_bytes() if manual_path.exists() else None) == before_manual
            assert not errors
            def save():
                return review.save() if review is not None else app.save_pdic(silent=True)
            if scenario == "typed-pdic-failure":
                with patch.object(app_module, "write_pdic", side_effect=OSError("test PDIC failure")):
                    try:
                        save()
                    except OSError:
                        pass
                assert disk() == before and manual_path.read_bytes() == before_manual
                assert visible_word() == expected
            if "sidecar-" in scenario:
                from picture_capture.proofreading import transactions
                actual_write = transactions._atomic_bytes
                def fail_typed_manual(path, payload):
                    if path == manual_path:
                        if scenario == "typed-sidecar-after-replace":
                            actual_write(path, payload)
                        raise OSError("test manual failure")
                    return actual_write(path, payload)
                with patch.object(transactions, "_atomic_bytes", fail_typed_manual):
                    assert save() is not False
                assert disk()[0][0] == expected
                if scenario == "typed-sidecar-after-replace":
                    assert manual()["word"] == expected
                else:
                    assert manual_path.read_bytes() == before_manual
                assert "人工" in app.status_var.get()
                if scenario == "typed-sidecar-newer":
                    expected = "再改𠯩"
                    type_word(expected)
            if scenario == "typed-deferred":
                app._schedule_deferred_page_save(sync_editors=True)
                app._flush_deferred_page_save()
            else:
                assert save() is not False
            app.update()
            if scenario == "typed-foreign":
                assert disk()[0][0] == expected and manual_path.read_bytes() == before_manual
                assert "人工" in app.status_var.get()
            else:
                assert_saved(expected)
                assert manual()["engine"] == "manual"
                assert entry.confidence is None and cand.get("confidence") is None
                assert entry.final_engine == cand["final_engine"] == "manual"
            if scenario == "typed-reopen":
                assert app.load_page(1) is not False
                assert app.load_page(0) is not False
                wait(lambda: app.current_page == pages[0] and len(app.entry_editor_bindings) == 2)
                editor, entry = bound()
                assert editor.get() == entry.word == disk()[0][0] == manual()["word"] == expected
                assert entry.confidence is None and entry.final_engine == "manual"
                cand = app._candidate_for_entry(entry)
                # Existing durable typed choice is the prior source for a new menu choice.
                invoke(actual_menu(editor, entry, cand), 2)
                assert_saved(second)
            assert all(p.read_bytes() == data for p, data in source.items())
            return 0
        if scenario == "review-dirty":
            review.editors[0].insert("end", "尾")
            app.update()
            editor, entry, cand, menu = current_choice_menu()
            invoke(menu)
            assert_old()
            assert review.vars[0].get() == old_word + "尾"
            assert visible_word() == old_word + "尾"
            assert "未保存" in app.status_var.get()
            assert review.save()
            assert disk()[0][0] == old_word + "尾"
            return 0
        if scenario == "main-dirty":
            editor.insert("end", "尾")
            invoke(menu)
            assert_old()
            assert visible_word() == old_word + "尾"
            assert app.save_pdic(silent=True) is not False
            assert disk()[0][0] == old_word + "尾"
            return 0
        if scenario == "stale":
            original = disk()
            assert app.load_page(1) is not False
            # Retain a direct invocation of the stale callback even after Tk
            # has destroyed its original menu widget.
            app._fill_main_entry_from_ocr(entry, editor, cand, "tesseract", chosen)
            assert disk() == original and disk(pages[1]) == originals
            assert not errors
            return 0
        if scenario == "stale-redraw":
            old_editor, old_entry, old_cand = editor, entry, cand
            app.redraw()
            wait(lambda: bound()[0] is not old_editor)
            app._fill_main_entry_from_ocr(old_entry, old_editor, old_cand, "tesseract", chosen)
            assert disk() == originals and manual() is None and not errors
            return 0
        if scenario == "stale-candidate":
            app.ocr_review_candidates[:] = [dict(cand)]
            invoke(menu)
            assert_old()
            assert "归属" in app.status_var.get()
            return 0
        if scenario == "ambiguous-owner":
            # This deliberately leaves a nearby candidate visible but without
            # a trustworthy row owner; it is not permission to bind the ID.
            entry.candidate_id = ""
            invoke(menu)
            assert_old()
            assert entry.candidate_id == ""
            return 0
        if scenario == "missing-owner-exact":
            entry.candidate_id = ""
        if scenario == "duplicate":
            app.ocr_review_candidates.append(dict(cand))
            invoke(menu)
            assert_old()
            assert "归属" in app.status_var.get()
            return 0
        if scenario == "foreign-manual":
            manual_path = app._manual_selection_path()
            foreign = json.dumps({"version": 1, "page": "001", "overrides":
                {"c0": {"selected": True, "word": "外部", "engine": "manual"}}}).encode()
            manual_path.write_bytes(foreign)
            invoke(menu)
            assert disk() == originals and manual_path.read_bytes() == foreign
            assert entry.word == visible_word() == cand["word"] == old_word
            assert not errors
            return 0
        if scenario == "foreign-pdic":
            foreign = [("外部", 80, 76), originals[1]]
            assert write_pdic(pdic_path(pages[0]), [Entry(*r) for r in foreign], 640, ("001", "@", "002"))
            invoke(menu)
            assert disk() == foreign and manual() is None
            assert entry.word == visible_word() == cand["word"] == old_word
            assert not errors
            return 0
        if scenario in ("race-pdic", "race-manual"):
            original_save = app.save_pdic
            manual_path = app._manual_selection_path()
            foreign = json.dumps({"version": 1, "page": "001", "overrides":
                {"c0": {"selected": True, "word": "外部", "engine": "manual"}}}).encode()
            foreign_rows = [("外部", 80, 76), originals[1]]
            def race(*args, **kwargs):
                if scenario == "race-pdic":
                    write_pdic(pdic_path(pages[0]), [Entry(*r) for r in foreign_rows], 640, ("001", "@", "002"))
                else:
                    manual_path.write_bytes(foreign)
                return original_save(*args, **kwargs)
            with patch.object(app, "save_pdic", race):
                invoke(menu)
            assert not errors
            if scenario == "race-pdic":
                assert disk() == foreign_rows and manual() is None
            else:
                assert disk() == originals and manual_path.read_bytes() == foreign
            assert app.__dict__.get("_deferred_save_uncertain", False)
            return 0
        if scenario in ("race-after-pdic", "race-after-manual"):
            original_flush = app._flush_pending_manual_override
            foreign_rows = [("外部", 80, 76), originals[1]]
            def race_flush():
                if scenario == "race-after-manual":
                    original_flush()
                write_pdic(pdic_path(pages[0]), [Entry(*r) for r in foreign_rows], 640, ("001", "@", "002"))
                if scenario == "race-after-pdic":
                    original_flush()
            with patch.object(app, "_flush_pending_manual_override", race_flush):
                invoke(menu)
            assert disk() == foreign_rows and not errors
            assert app.__dict__.get("_deferred_save_uncertain", False)
            assert "未确认" in app.status_var.get()
            if scenario == "race-after-pdic":
                assert manual() is None
            else:
                assert manual()["word"] == persisted
            return 0
        if scenario == "deferred-old":
            app._schedule_deferred_page_save(sync_editors=False)
            assert app.__dict__.get("_deferred_save_snapshot") is not None
            invoke(menu)
            assert_saved(persisted)
            assert app.__dict__.get("_deferred_save_snapshot") is None
            app._flush_deferred_page_save()
            assert_saved(persisted)
        elif scenario == "main-after-replace":
            real = app_module.write_pdic
            def fail_after(*args, **kwargs):
                real(*args, **kwargs)
                raise OSError("after real PDIC publication")
            with patch.object(app_module, "write_pdic", fail_after):
                invoke(menu)
            assert disk()[0][0] == persisted and manual() is None
            assert visible_word() == persisted and not errors
            frozen = pdic_path(pages[0]).stat().st_mtime_ns
            editor, entry, cand, menu = current_choice_menu()
            invoke(menu)
            assert_saved(persisted)
            assert pdic_path(pages[0]).stat().st_mtime_ns == frozen
        elif scenario == "main-write-failure":
            with patch.object(app_module, "write_pdic", side_effect=OSError("test disk write denied")):
                invoke(menu)
            assert_old()
            assert visible_word() == old_word
            editor, entry, cand, menu = current_choice_menu()
            invoke(menu)
            assert_saved(persisted)
        elif scenario in ("review-write-failure", "review-after-replace", "review-simplified-failure"):
            if scenario == "review-simplified-failure":
                review.simplified_vars[0].set("人工简体")
                app.update()
                editor, entry, cand, menu = current_choice_menu()
            if scenario == "review-after-replace":
                real = direct_review_save._publish
                attempted = []
                def fail_after(path, data):
                    real(path, data)
                    if not attempted:
                        attempted.append(path)
                        raise OSError("after real PDIC replacement")
                failing_writer = fail_after
            else:
                failing_writer = lambda *_: (_ for _ in ()).throw(OSError("test disk write denied"))
            with patch.object(direct_review_save, "_publish", failing_writer):
                invoke(menu)
            assert_old()
            assert review.vars[0].get() == visible_word() == old_word
            if scenario == "review-simplified-failure":
                assert review.simplified_vars[0].get() == "人工简体"
                assert review.save()
                from picture_capture.persistence.project_storage import simplified_review_path_for_image
                from picture_capture.proofreading.simplified_review import read_records, entry_key
                assert read_records(simplified_review_path_for_image(pages[0]))[entry_key(80, 76)]["text"] == "人工简体"
                assert disk() == originals and manual() is None
                return 0
            editor, entry, cand, menu = current_choice_menu()
            invoke(menu)
            assert_saved(persisted)
        elif scenario in ("manual-failure", "review-manual-failure", "manual-after-replace", "retry-dirty"):
            real = selection._atomic_bytes
            target = app._manual_selection_path()
            def fail(path, data):
                if path == target:
                    if scenario == "manual-after-replace":
                        real(path, data)
                    raise OSError("test manual record publication failure")
                return real(path, data)
            with patch.object(selection, "_atomic_bytes", fail):
                invoke(menu)
            assert disk()[0][0] == persisted and visible_word() == persisted
            assert not errors
            assert not (app.status_var.get().startswith("已填入 OCR 结果"))
            if scenario != "manual-after-replace":
                assert manual() is None
            if scenario == "retry-dirty":
                review.editors[0].insert("end", "尾")
                app.update()
                editor, entry, cand, menu = current_choice_menu()
                invoke(menu)
                assert review.vars[0].get() == persisted + "尾"
                assert disk()[0][0] == persisted and manual() is None and not errors
                # Copy/restore the new draft before resolving the prior
                # partial selection, then it can be deliberately reapplied.
                review.vars[0].set(persisted)
                app.update()
            # Retry must recover only the sidecar, never rewrite the PDIC.
            frozen = pdic_path(pages[0]).read_bytes()
            modified = pdic_path(pages[0]).stat().st_mtime_ns
            editor, entry, cand, menu = current_choice_menu()
            invoke(menu)
            assert_saved(persisted)
            assert pdic_path(pages[0]).read_bytes() == frozen
            assert pdic_path(pages[0]).stat().st_mtime_ns == modified
            assert not app.__dict__.get("_deferred_save_uncertain", False)
        else:
            if scenario == "review-other":
                review.editors[1].insert("end", "尾")
                app.update()
            elif scenario == "main-other":
                other = next(w for w, e in app.entry_editor_bindings if e.x == 85)
                other.insert("end", "尾")
            elif scenario == "review-equal":
                review.vars[0].set(persisted)
                app.update()
            elif scenario == "review-simplified":
                review.simplified_vars[0].set("人工简体")
                app.update()
            editor, entry, cand, menu = current_choice_menu()
            invoke(menu)
            assert_saved(persisted, "第二尾" if scenario in ("review-other", "main-other") else "第二")
            if scenario == "review-simplified":
                from picture_capture.persistence.project_storage import simplified_review_path_for_image
                from picture_capture.proofreading.simplified_review import read_records, entry_key
                assert read_records(simplified_review_path_for_image(pages[0]))[entry_key(80, 76)]["text"] == "人工简体"
            if scenario in ("overflow", "nonfinite"):
                assert entry.confidence is None
            if scenario == "issues":
                assert cand["issue_types"] == ["MANUAL_OVERRIDE"]
            if scenario in ("repeat", "review-repeat"):
                editor, entry, cand, menu = current_choice_menu()
                invoke(menu, 2)
                assert_saved(second)
                persisted = second
        if review is not None:
            review._close_review()
            wait(lambda: app.review_window is None)
        assert app.load_page(1) is not False
        assert disk(pages[1]) == originals
        assert app.load_page(0) is not False
        assert disk()[0] == (persisted, 80, 76)
        re_editor, re_entry = bound()
        assert re_entry.word == re_editor.get() == persisted
        assert manual()["word"] == persisted
        if scenario in ("reopen-repeat", "reopen-issues", "review-reopen-repeat"):
            # The raw OCR cache remains unchanged; the durable prior human
            # choice must be proven via the same PDIC row, not raw old text.
            if scenario == "review-reopen-repeat":
                app.open_review()
                wait(lambda: app.review_window is not None and len(app.review_window.editors) == 2)
                review = app.review_window
                re_editor, re_entry = bound()
            editor, entry = re_editor, re_entry
            cand = app._candidate_for_entry(entry)
            assert cand is not None
            invoke(actual_menu(editor, entry, cand), 2)
            assert_saved(second)
        assert all(p.read_bytes() == data for p, data in source.items())
    finally:
        app.destroy()
    return 0




def test_ordinary_save_guard_does_not_read_or_serialize_source(monkeypatch):
    from picture_capture.proofreading import main_ocr_choice_guard as guard
    def forbidden(*args, **kwargs):
        pytest.fail("ordinary saves must not pay the OCR choice source witness cost")
    monkeypatch.setattr(guard, "_bytes_or_absent", forbidden)
    monkeypatch.setattr(guard, "serialize_pdic_text", forbidden)
    guard.verify_main_ocr_choice_publication(object(), None, ())
    guard.verify_main_ocr_choice_manual_publication(type("App", (), {})())




def test_pending_receipt_refuses_stale_legacy_manual_flush(tmp_path):
    from types import SimpleNamespace
    import json
    from picture_capture.proofreading import main_ocr_choice_guard as guard
    from picture_capture.io.formats import pdic_path
    page = tmp_path / "001.png"
    path, manual = pdic_path(page), tmp_path / "001_manual_selection.json"
    expected = b"verified PDIC"
    path.write_bytes(expected)
    payload = {"version": 1, "page": "001", "overrides": {"c0": {"word": "甲", "selected": True}}}
    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf8")
    app = SimpleNamespace(current_page=page, _pending_manual_override_path=manual,
                          _pending_manual_override_payload=payload)
    app._main_ocr_choice_retry = guard._ChoiceRetry(1, page, 2, 3, "tesseract", "甲", expected, manual, encoded)
    guard.verify_main_ocr_choice_manual_publication(app)
    path.write_bytes(b"new independent PDIC")
    with pytest.raises(RuntimeError, match="未写入"):
        guard.verify_main_ocr_choice_manual_publication(app)
    path.write_bytes(expected)
    payload["overrides"]["c0"]["word"] = "乙"
    with pytest.raises(RuntimeError, match="未写入"):
        guard.verify_main_ocr_choice_manual_publication(app)


if __name__ == "__main__":
    raise SystemExit(_exercise(Path(sys.argv[1]), sys.argv[2]))
