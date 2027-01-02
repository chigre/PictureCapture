"""Native filtered review: per-page durable human word and OCR provenance."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("scenario", [
    "existing", "new", "repeat", "foreign", "duplicate", "cache-race",
    "manual-race", "manual-failure", "manual-after-replace", "pdic-failure",
    "no-cache", "unchanged-neighbour", "cache-removed", "unselected", "reopen",
])
def test_native_focused_words(tmp_path, scenario):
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
    from tkinter import messagebox
    from unittest.mock import patch
    from PIL import Image, ImageDraw
    from picture_capture import __version__, app as gui
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, write_pdic, read_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path, ocr_cache_root
    from picture_capture.proofreading import transactions
    from picture_capture.ocr.review_manual_selection import guard_pdic_manual_replay

    root = home / "dictionary"
    root.mkdir()
    ensure_project_storage(root, __version__)
    pages = [root / "001.png", root / "002.png"]
    initial, old, other = "啁𠯩", "甲𠯩", "第二"
    initial = initial if scenario == "new" else old
    caches = [ocr_cache_root(root) / f"{page.stem}.json" for page in pages]
    caches[0].parent.mkdir(parents=True, exist_ok=True)
    manuals = [cache.with_name(f"{cache.stem}_manual_selection.json") for cache in caches]
    for index, (page, cache, manual) in enumerate(zip(pages, caches, manuals)):
        with Image.new("RGB", (640, 460), "white") as image:
            draw = ImageDraw.Draw(image)
            for y in (75, 180):
                draw.rectangle((70, y, 210, y+12), fill="black")
            image.save(page)
        assert write_pdic(pdic_path(page), [Entry(initial, 80, 76), Entry(other, 85, 182)],
                          640, (page.stem, pages[index-1].stem if index else "@",
                                pages[index+1].stem if index+1 < len(pages) else "@"))
        candidate = {"candidate_id": "c0", "source_x": 80, "source_y": 76, "column": 1,
            "word": "啁𠯩", "selected": True, "final_engine": "paddle", "confidence": .8,
            "issue_types": [], "paddle": {"lemma": "啁𠯩", "confidence": .8}}
        candidates = [candidate]
        if scenario == "unselected" and index == 1:
            candidates[0]["selected"] = False
        if scenario == "duplicate" and index == 1:
            candidates.append({**candidate, "candidate_id": "other-c0"})
        if not (scenario == "no-cache" and index == 1):
            cache.write_text(json.dumps({"signature": "same", "review_candidates": candidates,
                "final_entries": [{"candidate_id": "c0", "x": 80, "y": 76, "word": "啁𠯩",
                                  "confidence": .8, "ocr_source": "paddle"}]}, ensure_ascii=False), encoding="utf8")
        if scenario != "new" and not (scenario in ("no-cache", "unselected") and index == 1):
            record = {"selected": True, "word": old, "engine": "manual"}
            if scenario == "foreign" and index == 1:
                record["foreign"] = {"keep": True}
            manual.write_text(json.dumps({"version": 1, "page": page.stem, "overrides": {"c0": record}},
                                        ensure_ascii=False), encoding="utf8")
    immutable = {p: p.read_bytes() for p in pages + caches if p.exists()}
    previous = [p.read_bytes() if p.exists() else None for p in manuals]
    pdic_before = [pdic_path(p).read_bytes() for p in pages]
    AppSettings(columns=1, column_width=500, review_network_lookup_enabled=False).to_json(settings_path(root))
    try:
        app = build_application().PictureCaptureApp()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and "display" in str(exc).lower():
            print(exc, file=sys.stderr)
            return 77
        raise
    errors, warnings = [], []
    app.report_callback_exception = lambda *args: errors.append(str(args[1]))
    app.show_error = lambda title, err: errors.append(str(err))
    saved = ["第一人工𠯩", "第二人工𠯩"]

    def wait(predicate):
        until = monotonic() + 16
        while monotonic() < until:
            app.update()
            if predicate():
                return
            sleep(.01)
        raise AssertionError((app.status_var.get(), errors, warnings))

    def disk(i):
        return [(e.word, e.x, e.y) for e in read_pdic(pdic_path(pages[i]))]

    def record(i):
        return json.loads(manuals[i].read_text(encoding="utf8"))["overrides"]["c0"]

    try:
        with patch.object(messagebox, "showerror", lambda *a, **k: errors.append(str(a[0]))), \
             patch.object(messagebox, "showwarning", lambda *a, **k: warnings.append(str(a[0]))):
            app._load_project(root)
            wait(lambda: app.current_page == pages[0] and not app._ui_worker_key_active("project-load")
                 and len(app.entry_editor_bindings) == 2)
            app.autosave_var.set(False)
            app.toggle_autosave()
            app.open_review()
            wait(lambda: app.review_window is not None and len(app.review_window.editors) == 2)
            review = app.review_window
            review.focused_page_range_var.set("1-2")
            review.focused_include_mismatch_var.set(False)
            review.focused_include_characters_var.set(False)
            review.focused_exclude_single_var.set(False)
            review.focused_exclude_reference_var.set(False)
            review.focused_risk_priority_var.set(False)
            review.focused_batch_size_var.set("20")
            review.run_focused_filter()
            wait(lambda: len(getattr(review, "filter_vars", [])) == 4)
            targets = review._filter_current_batch_targets
            rows = {t["page_index"]: j for j, t in enumerate(targets) if (t["x"], t["y"]) == (80,76)}
            assert set(rows) == {0,1}
            if scenario == "cache-race":
                newer = json.loads(caches[1].read_text(encoding="utf8"))
                newer["review_candidates"][0]["candidate_id"] = "foreign-id"
                caches[1].write_text(json.dumps(newer, ensure_ascii=False), encoding="utf8")
                immutable[caches[1]] = caches[1].read_bytes()
            if scenario == "cache-removed":
                caches[1].unlink()
                immutable.pop(caches[1])
            for i, j in rows.items():
                if scenario != "unchanged-neighbour" or i == 0:
                    review.filter_vars[j].set(saved[i])
            original_atomic = transactions._atomic_bytes
            original_writer = gui._write_pdic_atomic

            def atomic(path, data):
                if path == manuals[1] and scenario == "manual-failure":
                    raise OSError("synthetic manual file fault")
                original_atomic(path, data)
                if path == manuals[1] and scenario == "manual-after-replace":
                    raise OSError("synthetic after-replace fault")

            def writer(path, *args):
                if path == pdic_path(pages[1]) and scenario == "pdic-failure":
                    raise OSError("synthetic PDIC file fault")
                original_writer(path, *args)
                if path == pdic_path(pages[1]) and scenario == "manual-race":
                    manuals[1].write_text('{"foreign":true}', encoding="utf8")

            with patch.object(gui, "_write_pdic_atomic", writer), patch.object(transactions, "_atomic_bytes", atomic):
                review._flush_focused_changes_now()
                wait(lambda: not review._filter_save_running)
            assert disk(0) == [(saved[0],80,76),(other,85,182)]
            assert record(0) == {"selected":True, "word":saved[0], "engine":"manual"}
            guard_pdic_manual_replay(caches[0], pages[0])
            if scenario == "pdic-failure":
                assert pdic_path(pages[1]).read_bytes() == pdic_before[1]
                assert manuals[1].read_bytes() == previous[1]
                assert review._filter_save_uncertain_pages
                assert errors
            elif scenario == "unchanged-neighbour":
                assert pdic_path(pages[1]).read_bytes() == pdic_before[1]
                assert manuals[1].read_bytes() == previous[1]
            else:
                assert disk(1) == [(saved[1],80,76),(other,85,182)]
                assert not review._filter_save_uncertain_pages
                assert not review._filter_pending_changes
                if scenario in ("foreign","duplicate","cache-race","manual-failure","cache-removed"):
                    assert manuals[1].read_bytes() == previous[1]
                    assert warnings
                    if scenario in ("foreign", "duplicate", "manual-failure"):
                        with pytest.raises(RuntimeError, match="PDIC"):
                            guard_pdic_manual_replay(caches[1], pages[1])
                elif scenario == "manual-race":
                    assert manuals[1].read_text(encoding="utf8") == '{"foreign":true}'
                    assert warnings
                elif scenario == "unselected":
                    assert not manuals[1].exists()
                    assert warnings
                elif scenario == "no-cache":
                    assert not manuals[1].exists()
                    assert not warnings
                else:
                    assert record(1) == {"selected":True,"word":saved[1],"engine":"manual"}
                    guard_pdic_manual_replay(caches[1], pages[1])
                    assert not warnings
            if scenario == "repeat":
                for i, j in rows.items():
                    saved[i] += "尾"
                    review.filter_vars[j].set(saved[i])
                review._flush_focused_changes_now()
                wait(lambda: not review._filter_save_running)
                for i in range(2):
                    assert record(i)["word"] == disk(i)[0][0] == saved[i]
                    guard_pdic_manual_replay(caches[i], pages[i])
            if scenario == "reopen":
                review._finish_close_review()
                wait(lambda: app.review_window is None)
                app._load_project(root)
                wait(lambda: app.current_page == pages[0] and not app._ui_worker_key_active("project-load")
                     and len(app.entry_editor_bindings) == 2)
                current = [e for e in app.entries if (e.x,e.y) == (80,76)]
                assert len(current) == 1
                assert current[0].word == saved[0] and current[0].confidence is None
                assert current[0].manually_selected and current[0].final_engine == "manual"
            assert all(p.read_bytes() == raw for p, raw in immutable.items())
            if scenario != "pdic-failure":
                assert not errors, (errors,warnings,app.status_var.get())
    finally:
        app.destroy()
    return 0



@pytest.mark.parametrize("race", ["pdic", "raw", "manual", "scan", "session", "none"])
def test_optional_publication_rechecks_actual_writer_receipt(tmp_path, race):
    import json
    from PIL import Image
    from picture_capture import __version__, app as gui
    from picture_capture.models import Entry
    from picture_capture.io.formats import pdic_path, write_pdic, read_pdic
    from picture_capture.persistence.project_storage import ensure_project_storage, ocr_cache_root
    from picture_capture.proofreading.focused_crop_source_fingerprint import (
        focused_scan_source_witness, focused_save_source_witness,
    )
    from picture_capture.proofreading.focused_word_provenance import (
        prepare_focused_words, finish_focused_words,
    )
    ensure_project_storage(tmp_path, __version__)
    page = tmp_path / "001.png"
    Image.new("RGB", (200, 300), "white").save(page)
    path = pdic_path(page)
    write_pdic(path, [Entry("啁𠯩", 20, 30), Entry("第二", 20, 80)], 200, ("001", "@", "@"))
    cache = ocr_cache_root(tmp_path) / "001.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"review_candidates": [
        {"candidate_id": "c0", "source_x": 20, "source_y": 30, "selected": True},
        {"candidate_id": "c1", "source_x": 20, "source_y": 80, "selected": True},
    ]}), encoding="utf8")
    manual = cache.with_name("001_manual_selection.json")
    initial = {"version": 1, "page": "001", "overrides": {
        "c0":{"selected": True, "word": "啁𠯩", "engine": "manual"},
        "c1":{"selected": True, "word": "第二", "engine": "lens"},
    }}
    manual.write_text(json.dumps(initial, ensure_ascii=False), encoding="utf8")
    change = {"page_index":0,"x":20,"y":30,"original_word":"啁𠯩","new_word":"新𠯩",
        "_focused_save_source_witness": focused_save_source_witness(page),
        "_focused_scan_source_witness": focused_scan_source_witness(page, path, cache)}
    before = manual.read_bytes()
    plan = prepare_focused_words(tmp_path, [page], 0, [change])
    assert plan.encoded is not None
    saved, conflicts = gui._apply_focused_review_page_updates(page,[page],0,[change])
    assert saved == [(0,20,30,"新𠯩")] and not conflicts
    if race == "pdic":
        # Foreign other-row change after the writer verified all its fields.
        write_pdic(path,[Entry("新𠯩",20,30),Entry("更新",20,80)],200,("001","@","@"))
    if race == "raw":
        cache.write_text("{}",encoding="utf8")
    if race == "manual":
        manual.write_text('{"foreign":true}',encoding="utf8")
        before = manual.read_bytes()
    if race == "scan":
        Image.new("RGB",(200,300),"black").save(page)
    source = {p:p.read_bytes() for p in (page,path,cache)}
    warning = finish_focused_words(page,plan,saved,session_current=lambda:race!="session")
    assert warning == (race!="none")
    assert all(p.read_bytes()==raw for p,raw in source.items())
    assert read_pdic(path)[0].word=="新𠯩"
    if race != "none":
        assert manual.read_bytes()==before
    else:
        final = json.loads(manual.read_text(encoding="utf8"))
        assert final["overrides"]["c0"] == {"selected":True,"word":"新𠯩","engine":"manual"}
        assert final["overrides"]["c1"] == initial["overrides"]["c1"]



if __name__ == "__main__":
    sys.exit(_exercise(Path(sys.argv[1]), sys.argv[2]))
