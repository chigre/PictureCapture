"""Native source/crop output is invariant across Pillow palette representations."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_native_indexed_alpha_matches_opaque_white_composite(tmp_path):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                         "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
                            env=env, capture_output=True, text=True, timeout=90)
    if result.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(result.stderr.strip())
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise(home):
    from contextlib import closing
    from time import monotonic, sleep
    import tkinter as tk
    from PIL import Image, ImageDraw, ImageTk
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    root = home / "dictionary"
    root.mkdir()
    ensure_project_storage(root, __version__)
    first, second = root / "001.png", root / "002.png"
    with Image.new("P", (640, 460)) as indexed:
        indexed.putpalette([14, 28, 42, 0, 0, 255, 20, 20, 20])
        draw = ImageDraw.Draw(indexed)
        for y in (75, 180):
            draw.rectangle((70, y, 210, y + 12), fill=1)
            draw.rectangle((70, y+13, 190, y+22), fill=2)
        indexed.save(first, transparency=bytes([0, 128]))
    # Independent reference: exact composited colors from the fixture's
    # specified alpha (including the omitted opaque palette entry).
    with Image.new("RGB", (640, 460), "white") as composite:
        draw = ImageDraw.Draw(composite)
        for y in (75, 180):
            draw.rectangle((70, y, 210, y+12), fill=(127, 127, 255))
            draw.rectangle((70, y+13, 190, y+22), fill=(20, 20, 20))
        composite.save(second)
        expected = composite.tobytes()
    source = {page: page.read_bytes() for page in (first, second)}
    rows = [("啁𠯩", 80, 76), ("第二", 85, 182)]
    for page in (first, second):
        assert write_pdic(pdic_path(page), [Entry(*row) for row in rows], 640, (page.stem, "@", "@"))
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
    app.show_error = lambda title, exc: errors.append((title, exc))

    def wait(predicate):
        until = monotonic() + 15
        while monotonic() < until:
            app.update()
            assert not errors, errors
            if predicate():
                return
            sleep(.01)
        raise AssertionError(f"timed out: {app.status_var.get()}")

    def sig(im):
        return im.mode, im.size, im.tobytes()

    def snapshot(page, *, edit=False):
        wait(lambda: app.current_page == page and app.image is not None
             and len(app.entry_editor_bindings) == 2 and not app._ui_worker_key_active("project-load"))
        assert app.image.tobytes() == expected
        with closing(ImageTk.getimage(app.photo)) as main:
            main_sig = sig(main)
        app.open_review()
        review = app.review_window
        wait(lambda: review._rendered_page_stem == page.stem and len(review.editors) == 2
             and len(review._review_display_crops) == 2 and len(review.thumbnails) == 2)
        canonical = tuple(sig(crop) for crop in review._review_display_crops)
        actual = []
        for thumbnail in review.thumbnails:
            with closing(ImageTk.getimage(thumbnail)) as displayed:
                actual.append(sig(displayed))
        assert [(v.get(), e.x, e.y) for v, e in zip(review.vars, review._bound_row_entries())] == rows
        if edit:
            review.editors[0].insert("end", "甲")
            assert review.save()
            assert [(entry.word, entry.x, entry.y) for entry in read_pdic(pdic_path(page))] == [
                ("啁𠯩甲", 80, 76), rows[1]]
        review._close_review()
        wait(lambda: app.review_window is None)
        return main_sig, canonical, tuple(actual)

    try:
        app._load_project(root)
        a = snapshot(first, edit=True)
        assert app.load_page(1) is not False
        b = snapshot(second)
        assert a == b
        assert app.load_page(0) is not False
        assert app.image.tobytes() == expected
        assert next(w.get() for w, row in app.entry_editor_bindings if row.x == 80) == "啁𠯩甲"
        assert all(page.read_bytes() == raw for page, raw in source.items())
        assert not errors, errors
    finally:
        app.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(_exercise(Path(sys.argv[1])))
