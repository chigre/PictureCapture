"""Invalid optional OCR diagnostics must not strand a committed native page."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("scenario", ["startup-overflow", "sync-overflow", "async-overflow",
                                     "nonfinite", "audit-row", "audit-envelope"])
def test_native_optional_ocr_metadata_does_not_block_page_and_save(tmp_path, scenario):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                         "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), scenario],
                          env=env, capture_output=True, text=True, timeout=90)
    if proc.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(proc.stderr.strip())
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _exercise(home, scenario):
    import json
    import tkinter as tk
    from time import monotonic, sleep
    from PIL import Image, ImageDraw
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.ocr.final_decisions import build_final_decisions, final_decisions_path
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path, ocr_cache_root

    root = home / "dictionary"
    root.mkdir()
    ensure_project_storage(root, __version__)
    pages = [root / "001.png", root / "002.png"]
    originals = [("啁𠯩", 80, 76), ("第二", 85, 182)]
    bindings = []
    target_index = 0 if scenario in {"startup-overflow", "nonfinite", "audit-row", "audit-envelope"} else 1
    for index, page in enumerate(pages):
        with Image.new("RGB", (640, 460), "white") as image:
            draw = ImageDraw.Draw(image)
            for y in (75, 180):
                draw.rectangle((70, y, 210, y+12), fill="black")
            image.putpixel((20, 20), (index, index, index))
            image.save(page)
        rows = [Entry(*row, candidate_id=str(i)) for i, row in enumerate(originals)]
        assert write_pdic(pdic_path(page), rows, 640, (page.stem, "@", "@"))
        meta = [{"x": x, "y": y, "word": word, "candidate_id": str(i),
                 "confidence": .82 + i*.1, "parser_score": .5 + i*.1,
                 "ocr_source": "paddle"} for i, (word, x, y) in enumerate(originals)]
        candidates = [{"source_x": x, "source_y": y, "word": word, "candidate_id": str(i),
                       "confidence": .82+i*.1, "score": .5+i*.1, "selected": True,
                       "final_engine": "paddle", "issue_types": []}
                      for i, (word, x, y) in enumerate(originals)]
        if index == target_index:
            if scenario == "startup-overflow":
                meta[0]["confidence"] = 10**400
            elif scenario == "sync-overflow":
                meta[0]["parser_score"] = 10**400
            elif scenario == "async-overflow":
                meta = []  # exercise candidate-derived fallback scores
                candidates[0]["confidence"] = 10**400
                candidates[0]["score"] = 10**400
            elif scenario == "nonfinite":
                meta[0]["confidence"] = float("inf")
                meta[0]["parser_score"] = "nan"
                candidates[0]["paddle"] = {"lemma": "啁𠯩", "confidence": "inf"}
                candidates[0]["tesseract"] = {"lemma": "啁", "confidence": float("nan")}
        cache = ocr_cache_root(root) / f"{page.stem}.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"signature": "same-revision", "final_entries": meta,
                                     "review_candidates": candidates}, ensure_ascii=False), encoding="utf-8")
        bindings.append(cache)
        if index == target_index and scenario.startswith("audit-"):
            audit = build_final_decisions(rows, read_pdic(pdic_path(page)), candidates,
                                          cache_signature="same-revision")
            if scenario == "audit-row":
                audit["candidate_decisions"][0] = 12
            else:
                audit["final_only"] = "malformed"
                audit["summary"] = [5]
            report = final_decisions_path(cache)
            report.write_text(json.dumps(audit, ensure_ascii=False), encoding="utf-8")
            bindings.append(report)
    source = {p: p.read_bytes() for p in [*pages, *bindings]}
    AppSettings(columns=1, column_width=500, review_network_lookup_enabled=False).to_json(settings_path(root))
    try:
        app = build_application().PictureCaptureApp()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and "display" in str(exc).lower():
            print(exc, file=sys.stderr)
            return 77
        raise
    errors = []
    app.report_callback_exception = lambda *args: errors.append(args)
    # Surface a native callback failure instead of blocking the regression
    # harness on its modal error box. A successful load never invokes this.
    app.show_error = lambda title, exc: errors.append((title, exc))

    def wait(predicate):
        deadline = monotonic() + 12
        while monotonic() < deadline:
            app.update()
            assert not errors, errors
            if predicate():
                return
            sleep(.01)
        raise AssertionError(f"{scenario}: {app.status_var.get()}; actual page {app.current_page}; editors {len(app.entry_editor_bindings)}")

    def opened(page):
        return (app.current_page == page and app.image is not None
                and not app._ui_worker_key_active("project-load")
                and len(app.entry_editor_bindings) == 2
                and all(widget.winfo_exists() and any(row is item for item in app.entries)
                        for widget, row in app.entry_editor_bindings))

    def rows(page):
        return [(r.word, r.x, r.y) for r in read_pdic(pdic_path(page))]

    try:
        app._load_project(root)
        wait(lambda: opened(pages[0]))
        app.autosave_var.set(False)
        app.toggle_autosave()
        if target_index:
            if scenario == "async-overflow":
                assert app._request_page_load(1)
                wait(lambda: opened(pages[1]))
            else:
                assert app.load_page(1) is not False
        page = pages[target_index]
        assert opened(page)
        assert app.image.getpixel((20, 20)) == (target_index,)*3
        first, second = sorted(app.entries, key=lambda r: r.y)
        assert first.candidate_id == "0" and second.candidate_id == "1"
        expected_confidence = None if scenario in ("startup-overflow", "async-overflow", "nonfinite") else .82
        expected_score = None if scenario in ("sync-overflow", "async-overflow", "nonfinite") else .5
        assert first.confidence == expected_confidence and first.parser_score == expected_score
        assert second.confidence == .82+.1 and second.parser_score == .6
        assert [row["candidate_id"] for row in app.ocr_review_candidates] == ["0", "1"]
        if scenario.startswith("audit-"):
            assert not any("final_decision" in row for row in app.ocr_review_candidates)
            assert not app.ocr_final_only_entries and not app.ocr_final_decision_summary
        if scenario == "nonfinite":
            from picture_capture.proofreading.text_helpers import _candidate_choice_rows
            assert all(row[3] is None for row in _candidate_choice_rows(app.ocr_review_candidates[0]))

        editor = next(w for w, row in app.entry_editor_bindings if row.x == 80)
        editor.insert("end", "甲")
        assert app.save_pdic(silent=True) is not False
        assert rows(page) == [("啁𠯩甲", 80, 76), originals[1]]
        app.open_review()
        review = app.review_window
        wait(lambda: len(review.editors) == 2 and review._rendered_page_stem == page.stem)
        assert review.vars[0].get() == "啁𠯩甲"
        review.editors[0].insert("end", "尾")
        assert review.save()
        edited = [("啁𠯩甲尾", 80, 76), originals[1]]
        assert rows(page) == edited
        review._close_review()
        wait(lambda: app.review_window is None)
        assert app.load_page(1 - target_index) is not False
        assert rows(pages[1-target_index]) == originals
        assert app.load_page(target_index) is not False
        assert rows(page) == edited
        assert next(w.get() for w, row in app.entry_editor_bindings if row.x == 80) == edited[0][0]
        app.open_review()
        reopened = app.review_window
        wait(lambda: len(reopened.editors) == 2 and reopened._rendered_page_stem == page.stem)
        assert [var.get() for var in reopened.vars] == [r[0] for r in edited]
        assert all(p.read_bytes() == data for p, data in source.items())
        assert not errors, errors
    finally:
        app.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(_exercise(Path(sys.argv[1]), sys.argv[2]))
