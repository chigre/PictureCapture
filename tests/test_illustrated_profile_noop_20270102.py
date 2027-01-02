"""Untouched illustrated Profile fields must not publish stale/rounded values."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("scenario", ["precision", "stale", "unchanged", "equivalent", "layout", "page", "edit", "invalid", "integer", "group", "layout-edit", "page-edit", "stale-edit"])
def test_native_illustrated_profile_commit(tmp_path, scenario):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA",
                                         "LOCALAPPDATA", "XDG_CONFIG_HOME",
                                         "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), scenario],
                          env=env, capture_output=True, text=True, timeout=90)
    if proc.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(proc.stderr.strip())
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _exercise(home, scenario):
    import tkinter as tk
    from tkinter import ttk
    from time import monotonic, sleep, perf_counter
    from PIL import Image
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.illustration.entries import IllustratedEntry, entry_path, read_entries, write_entries
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, profile_path, settings_path
    from picture_capture.profile.dictionary import write_project_profile, apply_project_profile_components
    from picture_capture.ui import workspace_tools

    root = home / "dict"
    root.mkdir()
    ensure_project_storage(root, __version__)
    pages = [root / "001.png", root / "002.png"]
    for page in pages:
        with Image.new("RGB", (640, 400), "white") as image:
            image.save(page)
        assert write_pdic(pdic_path(page), [Entry("啁𠯩", 40, 100)], 640, (page.stem, "@", "@"))
    annotation = IllustratedEntry("manual-one", 80, 100, 120, 40, ("啁𠯩", "word"), "啁𠯩", status="reviewed")
    write_entries(root, pages[0], [annotation], expected_ticket=None, image_size=(640, 400))
    precise = 7.123456789012345
    settings = AppSettings(dictionary_layout_kind="mixed",
                           illustrated_page_overrides={pages[0].name: "illustrated"},
                           illustrated_ocr_top_percent=precise,
                           review_network_lookup_enabled=False)
    settings.to_json(settings_path(root))
    write_project_profile(profile_path(root), settings, force=True)
    originals = {p: p.read_bytes() for p in [*pages, entry_path(root, pages[0]), *[pdic_path(p) for p in pages]]}
    try:
        app = build_application().PictureCaptureApp()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and "display" in str(exc).lower():
            print(exc, file=sys.stderr)
            return 77
        raise
    errors = []
    app.report_callback_exception = lambda *args: errors.append(args)
    def wait(predicate):
        deadline = monotonic() + 22
        while monotonic() < deadline:
            app.update()
            assert not errors, errors
            if predicate():
                return
            sleep(.01)
        raise AssertionError(app.status_var.get())
    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)
    def control(label, kind=ttk.Entry):
        labels = [w for w in descendants(panel) if isinstance(w, ttk.Label) and w.cget("text") == label]
        assert len(labels) == 1, (label, labels)
        candidates = [w for w in labels[0].master.winfo_children() if isinstance(w, kind)]
        assert len(candidates) == 1
        return candidates[0]
    def persist_current():
        app.settings.profile_last_validated_pages = [pages[0].name]
        app.save_settings()
        write_project_profile(profile_path(root), app.settings, app.settings.dictionary_profile_id, force=True)
    def persisted():
        return (settings_path(root).read_bytes(), profile_path(root).read_bytes())
    def edit(widget, value):
        widget.delete(0, "end")
        widget.insert(0, value)
    try:
        app._load_project(root)
        wait(lambda: app.current_page == pages[0] and app.image is not None and not app._ui_worker_key_active("project-load"))
        app.autosave_var.set(False)
        app.toggle_autosave()
        assert app.settings.illustrated_ocr_top_percent == precise
        title = "一、版面参数"
        workspace_tools.show_workspace_task(app, title)
        app.update()
        panel = app.workspace_tools_sections[title]
        top = control("顶部排除 %")
        lang = control("主索引语言")
        assert top.winfo_ismapped()
        # Observe the real persistence entry point while still calling it.
        writes = []
        save = app.save_settings
        def counted_save():
            writes.append(app.settings.illustrated_ocr_top_percent)
            return save()
        app.save_settings = counted_save
        persist_current()
        writes.clear()
        before = persisted()
        expected = precise
        changed = scenario in ("edit", "integer", "group", "layout-edit", "page-edit", "stale-edit")
        expected_field = None
        if scenario in ("stale", "stale-edit"):
            # An explicit edit in another view, not yet reflected in this field.
            app.settings.illustrated_ocr_top_percent = 13.987654321098765
            expected = app.settings.illustrated_ocr_top_percent
            persist_current()
            writes.clear()
            before = persisted()
            if scenario == "stale-edit":
                expected = 8.123456789012345
                edit(top, str(expected))
            top.event_generate("<FocusOut>")
        elif scenario == "precision":
            top.event_generate("<FocusOut>")
        elif scenario == "unchanged":
            lang.event_generate("<FocusOut>")
        elif scenario == "equivalent":
            edit(top, "7.1234567890123450")
            top.event_generate("<FocusOut>")
        elif scenario in ("layout", "page"):
            combo = control("词典版式" if scenario == "layout" else "当前页版式", ttk.Combobox)
            combo.event_generate("<<ComboboxSelected>>")
        elif scenario in ("integer", "group", "layout-edit", "page-edit"):
            if scenario == "integer":
                widget = control("每组最大行数")
                edit(widget, "12")
                widget.event_generate("<Return>")
                widget.event_generate("<FocusOut>")
                expected_field = ("illustrated_group_max_lines", 12)
            elif scenario == "group":
                widget = control("文字组归并", ttk.Combobox)
                widget.current(0)
                widget.event_generate("<<ComboboxSelected>>")
                expected_field = ("illustrated_grouping_mode", "strict")
            elif scenario == "layout-edit":
                widget = control("词典版式", ttk.Combobox)
                widget.current(1)
                widget.event_generate("<<ComboboxSelected>>")
                expected_field = ("dictionary_layout_kind", "illustrated")
            else:
                widget = control("当前页版式", ttk.Combobox)
                widget.current(0)
                widget.event_generate("<<ComboboxSelected>>")
                expected_field = ("illustrated_page_overrides", {})
        elif scenario == "edit":
            expected = 9.123456789012345
            edit(top, str(expected))
            top.event_generate("<Return>")
            top.event_generate("<FocusOut>")
        elif scenario == "invalid":
            edit(top, "nan")
            top.event_generate("<FocusOut>")
        elif scenario == "bench":
            start = perf_counter()
            for _ in range(20):
                lang.event_generate("<FocusOut>")
            elapsed = (perf_counter() - start) * 1000
            print(f"NOOP_BENCH writes={len(writes)} ms={elapsed:.6f}", flush=True)
            return 0
        assert not errors, errors
        assert app.settings.illustrated_ocr_top_percent == expected
        if changed:
            assert len(writes) == 1, writes
            assert not app.settings.profile_last_validated_pages
            assert persisted() != before
        else:
            assert len(writes) == 0, writes
            assert app.settings.profile_last_validated_pages == [pages[0].name]
            assert persisted() == before
        disk = AppSettings.from_json(settings_path(root))
        seeded = AppSettings()
        apply_project_profile_components(profile_path(root), seeded)
        assert disk.illustrated_ocr_top_percent == seeded.illustrated_ocr_top_percent == expected
        if expected_field:
            field, value = expected_field
            assert getattr(app.settings, field) == getattr(disk, field) == getattr(seeded, field) == value
        assert app.load_page(1) is not False
        assert app.load_page(0) is not False
        assert app.settings.illustrated_ocr_top_percent == expected
        assert float(top.get()) == expected
        assert read_entries(root, pages[0]) == [annotation]
        assert all(p.read_bytes() == original for p, original in originals.items() if p in pages or p == entry_path(root, pages[0]))
        for p in pages:
            assert [(r.word, r.x, r.y) for r in read_pdic(pdic_path(p))] == [("啁𠯩", 40, 100)]
        assert not errors, errors
    finally:
        app.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(_exercise(Path(sys.argv[1]), sys.argv[2]))
