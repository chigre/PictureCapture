"""Native workspace: hidden derived crop width is not a second source of truth.

The child process isolates Tk lifecycle and the saved session from other tests.
For a local repeatable microbenchmark run this file with a fresh private home
and --benchmark. No timing threshold is used by the regression suite.
"""
from pathlib import Path
from types import SimpleNamespace as NS
import hashlib
import json
import os
import subprocess
import sys
import time

import pytest


def test_native_hidden_crop_width_reopens_current_geometry(tmp_path):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA",
                                         "LOCALAPPDATA", "XDG_CONFIG_HOME",
                                         "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    child = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
                           env=env, capture_output=True, text=True, timeout=90)
    if child.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(child.stderr.strip())
    assert child.returncode == 0, child.stdout + child.stderr


def _exercise(home, *, benchmark=False):
    import tkinter as tk
    from PIL import Image
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path
    from picture_capture.layout.rows_cache import write_layout_rows_cache
    from picture_capture.ui import crop_width_equivalence as owner, workspace_tools as tools

    root = home / "dictionary"
    root.mkdir()
    ensure_project_storage(root, __version__)
    pages = [root / "001.png", root / "002.png"]
    size = (1000, 1600)
    for page in pages:
        with Image.new("RGB", size, (240,)*3) as image:
            image.save(page)
        assert write_pdic(pdic_path(page), [Entry("啁𠯩", 60, 100)], size[0], (page.stem, "@", "@"))
    scans = [hashlib.sha256(page.read_bytes()).hexdigest() for page in pages]
    AppSettings(columns=4, column_width=200, manual_x=20, gutter=20,
                crop_width_percent=10, review_network_lookup_enabled=False).to_json(settings_path(root))
    module = build_application()
    session = module.PictureCaptureApp._default_session_state_path()
    session.parent.mkdir(parents=True, exist_ok=True)
    session.write_text(json.dumps({
        "last_project": str(root), "last_page": pages[0].name, "last_page_index": 0,
        "image_suffix": ".png", "workspace_mode": "最大", "appearance_mode": "light",
    }), encoding="utf-8")
    try:
        app = module.PictureCaptureApp()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and "display" in str(exc).lower():
            print(exc, file=sys.stderr)
            return 77
        raise

    def wait_page(page):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            app.update()
            if (app.current_page == page and app.image is not None
                    and not app._ui_worker_key_active("project-load")
                    and not app._ui_worker_key_active("page-load")):
                return
            time.sleep(.01)
        raise AssertionError(app.status_var.get())

    def wait_primary(value):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            app.update()
            if app.settings.crop_width_percent == value and app._quick_autosave_job is None:
                return
            time.sleep(.01)
        raise AssertionError((app.settings.crop_width_percent, app.status_var.get()))

    def write_cache(index, first_width):
        columns = []
        for i in range(4):
            left = 20+220*i
            width = first_width if i == 0 else 200
            lines = [NS(y0=20+9*j, y1=26+9*j, first_x=left, anchor_x=left+3) for j in range(160)]
            columns.append(NS(index=i, left=left, right=left+width, lines=lines))
        layout = NS(transform=NS(kind="identity"), source_size=size, canonical_size=size,
                    body_top=12, body_bottom=1580, ordinary_line_height=6, columns=columns)
        path = write_layout_rows_cache(root, pages[index], index, app.settings, layout)
        assert path is not None
        return path

    original = owner.load_layout_rows_cache
    calls, elapsed = [], []
    def tracked(*args, **kwargs):
        start = time.perf_counter()
        result = original(*args, **kwargs)
        elapsed.append(time.perf_counter() - start)
        first = result.columns[0] if result else None
        calls.append((args[1].name, first.right-first.left if first else None))
        return result

    try:
        wait_page(pages[0])
        link = app._crop_width_equivalence
        assert not app.workspace_tools_visible
        owner.load_layout_rows_cache = tracked
        cache = write_cache(0, 260)
        write_cache(1, 180)
        # Make sure the test exercises a genuine valid cache, not a cheap miss.
        fresh = original(root, pages[0], 0, app.settings, source_size=size)
        assert len(fresh.columns) == 4 and fresh.columns[0].right == 280
        durations = []
        for _ in range(5 if benchmark else 1):
            start = time.perf_counter()
            for _ in range(100 if benchmark else 10):
                app.sync_quick_settings()
            durations.append(time.perf_counter()-start)
        if benchmark:
            print(json.dumps({"sync_ms_per_100": [round(t*1000, 3) for t in durations],
                              "reads": len(calls), "read_ms": round(sum(elapsed)*1000, 3),
                              "cache_bytes": cache.stat().st_size}))
        assert not calls
        assert app.settings.crop_width_percent == 10

        # A background layout changed while hidden, without a quick-settings
        # event. The first visible value must reflect the current cache.
        write_cache(0, 310)
        tools.show_workspace_task(app, "五、后期词典制作")
        app.update_idletasks()
        assert app.workspace_tools_visible and link.page_percent_var.get() == "3.1"
        assert calls == [("001.png", 310)]
        # A stale display receiving FocusOut must not modify the primary field.
        write_cache(0, 280)
        link.commit_page()
        assert app.quick_vars["crop_width_percent"].get() == "10.0"
        assert link.page_percent_var.get() == "2.8"
        # A true edit remains bidirectional, and explicit commit is idempotent.
        link.page_percent_var.set("5.6")
        link.commit_page()
        assert app.quick_vars["crop_width_percent"].get() == "20"
        app._quick_parameter_changed(immediate=True)
        wait_primary(20)
        assert app.settings.crop_width_percent == 20
        assert AppSettings.from_json(settings_path(root)).crop_width_percent == 20
        app.quick_vars["crop_width_percent"].set("10")
        app._quick_parameter_changed(immediate=True)
        wait_primary(10)
        assert app.settings.crop_width_percent == 10

        tools.hide_workspace_tools(app)
        calls.clear()
        app.change_page(1)
        wait_page(pages[1])
        assert not calls
        write_cache(1, 180)
        tools.toggle_workspace_tools(app)  # Direct shortcut reopening last tool.
        assert link.page_percent_var.get() == "1.8"
        assert calls == [("002.png", 180)]
        calls.clear()
        app.sync_quick_settings()  # Pinned, visible panel still eagerly follows page/settings.
        assert calls == [("002.png", 180)]

        tools.show_workspace_task(app, "二、显示设置")
        calls.clear()
        app.sync_quick_settings()
        assert not calls  # Popup open, crop panel not selected.
        write_cache(1, 240)
        tools.show_workspace_task(app, "五、后期词典制作")
        assert link.page_percent_var.get() == "2.4"
        assert calls == [("002.png", 240)]
        assert AppSettings.from_json(settings_path(root)).crop_width_percent == 10
        # A physically malformed cache must not block visible settings sync.
        # Use a genuine valid receipt and corrupt only its row-array shape.
        cache_path = write_cache(1, 240)
        malformed = json.loads(cache_path.read_text(encoding="utf-8"))
        malformed["layout"]["columns"] = 42
        cache_path.write_text(json.dumps(malformed), encoding="utf-8")
        app.sync_quick_settings()
        assert link.page_percent_var.get() == "2"
        assert app.settings.crop_width_percent == 10
        app.save_pdic()
        for page, digest in zip(pages, scans):
            assert hashlib.sha256(page.read_bytes()).hexdigest() == digest
            row = read_pdic(pdic_path(page))[0]
            assert (row.word, row.x, row.y) == ("啁𠯩", 60, 100)
    finally:
        owner.load_layout_rows_cache = original
        app.on_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(_exercise(Path(sys.argv[1]), benchmark="--benchmark" in sys.argv))
