"""Actual main-canvas marker events retain only a verified ordinary layer."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("scenario", [
    "middle-light", "middle-dark", "startup-receipt", "append", "first", "vertical", "repeat", "digit-width", "rtl-columns",
    "draft", "focus", "stale-settings", "missing-item", "foreign-child",
    "wordslist-change", "partial-paint", "moved-item", "selection", "membership-change", "caret", "label-refresh",
])
def test_native_main_marker_layer(tmp_path, scenario):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA",
                                         "LOCALAPPDATA", "XDG_CONFIG_HOME",
                                         "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    run = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                         str(tmp_path), scenario], env=env,
                         capture_output=True, text=True, timeout=90)
    if run.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(run.stderr.strip())
    assert run.returncode == 0, run.stdout + run.stderr


def _exercise(tmp_path, scenario):
    import hashlib
    from contextlib import closing
    from time import monotonic, sleep
    import tkinter as tk
    from PIL import Image, ImageTk
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    project = tmp_path / "dictionary"
    project.mkdir()
    ensure_project_storage(project, __version__)
    page = project / "001.png"
    with Image.new("RGB", (640, 600), "white") as scan:
        scan.save(page)
    other_page = project / "002.png"
    with Image.new("RGB", (640, 600), "white") as scan:
        scan.save(other_page)
    source = page.read_bytes()
    rows = [(f"啁𠯩{i}", 80, 70 + i * 27) for i in range(9 if scenario == "digit-width" else 10)]
    if scenario == "rtl-columns":
        rows = [(f"啁𠯩{i}", 80 if i < 5 else 350, 70 + (i % 5) * 40) for i in range(10)]
    assert write_pdic(pdic_path(page), [Entry(*r) for r in rows],
                      640, (page.stem, "@", "@"))
    AppSettings(columns=2 if scenario == "rtl-columns" else 1,
                layout_columns_policy="fixed", manual_x=80,
                column_width=220 if scenario == "rtl-columns" else 500, gutter=50,
                start_y=30, character_height=20,
                layout_text_direction="rtl" if scenario == "rtl-columns" else "ltr",
                layout_writing_mode="vertical-rl" if scenario == "vertical" else "horizontal-tb",
                review_network_lookup_enabled=False).to_json(settings_path(project))
    try:
        app = build_application().PictureCaptureApp()
    except tk.TclError as error:
        if sys.platform.startswith("linux") and "display" in str(error).lower():
            print(error, file=sys.stderr)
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

    def actual_snapshot():
        canvas = app.canvas
        identity = {}
        controls = []
        for i, entry in enumerate(app._ordered_entries_reading_order()):
            record = app._entry_visuals[id(entry)]
            for j, widget in enumerate(record["widgets"]):
                identity[str(widget)] = (i, j)
        for entry in app._ordered_entries_reading_order():
            record = app._entry_visuals[id(entry)]
            for widget in record["widgets"]:
                options = tuple((key, str(widget.cget(key))) for key in (
                    "background", "foreground", "font", "text", "state", "takefocus",
                    "highlightbackground", "highlightcolor", "highlightthickness",
                    "selectbackground", "selectforeground", "width", "height",
                    "insertbackground", "justify"
                ) if key in widget.keys())
                controls.append((type(widget).__name__, options,
                                 identity.get(str(widget.tk_focusNext()), str(widget.tk_focusNext())),
                                 identity.get(str(widget.tk_focusPrev()), str(widget.tk_focusPrev()))))
        items = []
        for item in canvas.find_all():
            kind = canvas.type(item)
            options = {}
            for k, value in canvas.itemconfigure(item).items():
                if len(value) != 5:
                    continue
                current = str(value[-1])
                if k == "window":
                    current = identity.get(current, current)
                if k in ("image", "activeimage", "disabledimage") and current:
                    photo = app.photo if current == str(app.photo) else app._pc_alpha_line_photos[item]
                    with closing(ImageTk.getimage(photo)) as image:
                        current = (image.mode, image.size, hashlib.sha256(image.tobytes()).hexdigest())
                if k == "tags":
                    current = tuple(t for t in canvas.gettags(item) if t != "current")
                options[k] = current
            items.append((kind, tuple(canvas.coords(item)), options))
        return items, controls, [(e.word, e.x, e.y) for e in app._ordered_entries_reading_order()]

    def click(y):
        # Real Tk dispatch, not a direct model append.
        x = round(250 * app.view_scale - app.canvas.canvasx(0))
        screen_y = round(y * app.view_scale - app.canvas.canvasy(0))
        assert 0 <= x < app.canvas.winfo_width()
        assert 0 <= screen_y < app.canvas.winfo_height()
        app.canvas.event_generate("<Button-1>", x=x, y=screen_y, state=0)
        assert not errors, errors
        app.update_idletasks()

    try:
        app._load_project(project)
        wait(lambda: app.current_page == page and app.image is not None
             and not app._ui_worker_key_active("project-load"))
        app.autosave_var.set(False)
        app.toggle_autosave()
        app.fit_page_height()
        if scenario == "middle-dark":
            app.set_appearance_mode("dark", persist=False)
        app.focus_force()
        app.update()
        if scenario != "startup-receipt":
            app.redraw()
        else:
            # The canonical fit repaint may happen while the project is
            # still being committed. A correct final receipt is usable
            # once that synchronous commit and viewport fit have settled.
            app._project_switch_committing = True
            try:
                app.redraw()
            finally:
                app._project_switch_committing = False
        app.update_idletasks()
        old = [w for w, _ in app.entry_editor_bindings]
        assert len(old) == len(rows)
        # Compare the actual same model native render; no direct writes
        # from the local display-only path are allowed.
        original_pdic = pdic_path(page).read_bytes()
        fallback = scenario in {"draft", "focus", "stale-settings", "missing-item",
                                "foreign-child", "wordslist-change", "partial-paint",
                                "moved-item", "selection", "membership-change", "caret", "label-refresh"}
        if scenario == "draft":
            old[0].delete(0, "end")
            old[0].insert(0, "啁𠯩尾")
        elif scenario == "focus":
            old[0].focus_force()
            app.update()
        elif scenario == "stale-settings":
            app.settings.headword_marker_color = "#0044ff"
        elif scenario == "missing-item":
            app.canvas.delete(app._entry_visuals[id(app.entries[1])]["canvas_items"][0])
        elif scenario == "moved-item":
            item = app._entry_visuals[id(app.entries[1])]["canvas_items"][0]
            app.canvas.move(item, 10, 10)
        elif scenario == "selection":
            old[0].selection_range(0, 1)
        elif scenario == "caret":
            old[0].icursor(0)
        elif scenario == "membership-change":
            app._project_words.add(app.entries[0].word)
        elif scenario == "foreign-child":
            unrelated = tk.Label(app.canvas, text="unrelated")
        elif scenario == "wordslist-change":
            (project / "wordslist.txt").write_text("啁𠯩0\n", encoding="utf-8")
        elif scenario == "label-refresh":
            refresh = type(app)._refresh_entry_index_labels
            type(app)._refresh_entry_index_labels = lambda self: None
        elif scenario == "partial-paint":
            draw = type(app)._draw_entry_overlay
            fired = False
            def fail_once(self, *args, **kwargs):
                nonlocal fired
                if not fired:
                    fired = True
                    tk.Label(self.canvas, text="unregistered partial widget")
                    raise tk.TclError("synthetic partial row paint")
                return draw(self, *args, **kwargs)
            type(app)._draw_entry_overlay = fail_once
        target = 340 if scenario == "append" else 45 if scenario in {"first", "label-refresh"} else 160
        try:
            click(target)
        finally:
            if scenario == "partial-paint":
                type(app)._draw_entry_overlay = draw
            if scenario == "label-refresh":
                type(app)._refresh_entry_index_labels = refresh
        assert len(app.entries) == len(rows) + 1
        assert pdic_path(page).read_bytes() == original_pdic
        surviving = {w for w, _ in app.entry_editor_bindings}
        if fallback:
            assert not set(old) & surviving
        else:
            assert set(old) <= surviving
        if scenario == "repeat":
            for extra_y in (45, 132, 340, 192):
                previous_controls = {w for w, _ in app.entry_editor_bindings}
                click(extra_y)
                assert previous_controls <= {w for w, _ in app.entry_editor_bindings}
            assert len(app.entries) == len(rows) + 5
        if scenario == "foreign-child":
            assert unrelated.winfo_exists()
            unrelated.destroy()
        if scenario == "partial-paint":
            assert fired
            assert set(app.canvas.winfo_children()) == {app.page_size_row, *app.overlay_widgets}
        # Preserve the exact image, widget theme, position, stacking and
        # native traversal behavior relative to a canonical full rebuild.
        app.focus_force()
        app.update_idletasks()
        before = actual_snapshot()
        app.redraw()
        app.update_idletasks()
        after = actual_snapshot()
        assert before == after
        if scenario == "draft":
            assert any(e.word == "啁𠯩尾" for e in app.entries)
        expected = [(e.word, e.x, e.y) for e in app._ordered_entries_reading_order()]
        app.save_pdic()
        assert [(e.word, e.x, e.y) for e in read_pdic(pdic_path(page))] == expected
        assert page.read_bytes() == source
        assert app.load_page(1) is not False
        wait(lambda: app.current_page == other_page and app.image is not None)
        assert app.load_page(0) is not False
        wait(lambda: app.current_page == page and app.image is not None)
        assert [(e.word, e.x, e.y) for e in app._ordered_entries_reading_order()] == expected
        assert page.read_bytes() == source
    finally:
        app.on_close()
    return 0


if __name__ == "__main__":
    sys.exit(_exercise(Path(sys.argv[1]), sys.argv[2]))
