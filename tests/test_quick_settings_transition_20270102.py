"""Native quick-panel drafts must survive a fast page/project/close transition."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("scenario", ["page", "async-page", "saved-page", "close", "switch", "switch-late", "invalid", "disk-error", "explicit"])
def test_native_quick_settings_transition(tmp_path, scenario):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA",
                                         "LOCALAPPDATA", "XDG_CONFIG_HOME",
                                         "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                             str(tmp_path), scenario], env=env, capture_output=True,
                            text=True, timeout=90)
    if result.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(result.stderr.strip())
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise(tmp_path, scenario):
    import tkinter as tk
    from time import monotonic, sleep
    from PIL import Image
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    def make_project(name):
        root = tmp_path / name
        root.mkdir()
        ensure_project_storage(root, __version__)
        AppSettings(columns=1, column_width=300).to_json(settings_path(root))
        pages = [root / "001.png", root / "002.png"]
        for page, width in zip(pages, (640, 1000)):
            with Image.new("RGB", (width, 400), "white") as image:
                image.save(page)
            assert write_pdic(pdic_path(page), [Entry("啁𠯩", 80, 76)],
                              width, (page.stem, "@", "@"))
        return root, pages

    project, pages = make_project("old")
    other, _ = make_project("new")
    source = [page.read_bytes() for page in pages]
    try:
        app = build_application().PictureCaptureApp()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and "display" in str(exc).lower():
            print(exc, file=sys.stderr)
            return 77
        raise
    errors = []
    app.report_callback_exception = lambda *args: errors.append(args)
    app._load_project(project)

    def wait(predicate):
        deadline = monotonic() + 22
        while monotonic() < deadline:
            app.update()
            assert not errors, errors
            if predicate():
                return
            sleep(.01)
        raise AssertionError(app.status_var.get())

    def disk(root=project):
        return AppSettings.from_json(settings_path(root)).column_width

    def edit(value):
        app.quick_vars["column_width"].set(value)
        assert app._quick_autosave_job is not None

    destroyed = False
    try:
        wait(lambda: app.current_page == pages[0] and app.image is not None)
        app.autosave_var.set(False)
        app.toggle_autosave()
        assert disk() == 300
        # 60% of the outgoing 640px scan, not the incoming 1000px scan.
        if scenario == "invalid":
            app.quick_pixel_vars["column_width"].set("inf")
            assert not errors, errors
            assert app._quick_autosave_job is not None
            wait(lambda: app._quick_autosave_job is None)
            assert disk() == 300
            editor = next(w for w, row in app.entry_editor_bindings if row.x == 80)
            editor.delete(0, "end")
            editor.insert(0, "啁𠯩尾")
            assert app.load_page(1) is False
            assert app.current_page == pages[0]
            assert [(r.word, r.x, r.y) for r in read_pdic(pdic_path(pages[0]))] == [("啁𠯩尾", 80, 76)]
            assert app.quick_pixel_vars["column_width"].get() == "inf"
            app.on_close()
            assert app.winfo_exists()
            assert app.quick_pixel_vars["column_width"].get() == "inf"
            app._load_project(other)
            assert app.project.root == project
            assert not app._ui_worker_key_active("project-load")
        if scenario == "switch-late":
            app._load_project(other)
        edit("60")
        if scenario == "disk-error":
            save = app.save_settings
            def fail():
                raise OSError("injected settings disk error")
            app.save_settings = fail
            assert app.load_page(1) is False
            assert app.current_page == pages[0]
            assert app.quick_vars["column_width"].get() == "60"
            assert disk() == 300
            app.save_settings = save
        if scenario == "close":
            app.on_close()
            destroyed = True
        elif scenario in ("switch", "switch-late"):
            if scenario == "switch":
                app._load_project(other)
            wait(lambda: app.project.root == other)
            assert disk(other) == 300
        elif scenario == "explicit":
            assert app.apply_quick_settings(persist=True)
            assert app._quick_autosave_job is None
        elif scenario == "async-page":
            assert app._request_page_load(1)
            wait(lambda: app.current_page == pages[1])
        elif scenario == "saved-page":
            app.save_pdic(silent=True)
            assert app.load_page(1, skip_current_save=True) is not False
            assert app.current_page == pages[1]
        else:
            assert app.load_page(1) is not False
            assert app.current_page == pages[1]
        assert disk() == 384
        if scenario in ("page", "async-page", "saved-page", "invalid", "disk-error"):
            assert app.settings.column_width == 384
            assert app.quick_pixel_vars["column_width"].get() == "384"
            assert float(app.quick_vars["column_width"].get()) == 38.4
        assert not errors, errors
        assert [page.read_bytes() for page in pages] == source
        expected_word = "啁𠯩尾" if scenario == "invalid" else "啁𠯩"
        assert [[(r.word, r.x, r.y) for r in read_pdic(pdic_path(p))] for p in pages] == [
            [(expected_word, 80, 76)], [("啁𠯩", 80, 76)]
        ]
    finally:
        if not destroyed:
            app.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(_exercise(Path(sys.argv[1]), sys.argv[2]))
