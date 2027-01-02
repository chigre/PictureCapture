"""A successful app close must drain page display timers it owns."""

import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk

import pytest

from picture_capture.bootstrap.application import build_application
from picture_capture.ui.workspace_tools import set_sidebar_mode


def test_close_cancels_pending_page_display_callbacks(tmp_path):
    # _tkinter/Tcl retain process-level state across interpreters. Exercise a
    # fresh real Tk application, as in normal launch, without other tests'
    # interpreter setup and teardown affecting this shutdown assertion.
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "XDG_CONFIG_HOME"), str(tmp_path))}
    result = subprocess.run([sys.executable, str(Path(__file__).resolve())],
                            env=env, capture_output=True, text=True, timeout=30)
    if result.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(result.stderr.strip())
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise_close():
    try:
        root = build_application().PictureCaptureApp()
    except tk.TclError as exc:
        missing_display = str(exc).lower()
        if sys.platform.startswith("linux") and (
                "no display name" in missing_display or "couldn't connect to display" in missing_display):
            print(exc, file=sys.stderr)
            return 77
        raise
    closed = False
    try:
        root.update()
        set_sidebar_mode(root, "最大")
        root._page_list_sort_column = "page"
        root._schedule_page_list_resort()
        root._schedule_page_cell_overlay_refresh()
        root.tk.eval("set after_errors [list]; proc bgerror {message} {lappend ::after_errors $message}")
        root.on_close()
        closed = True
        root.tk.eval("after 160 {set ::closed_test_done yes}; vwait ::closed_test_done")
        assert not root.tk.eval("set after_errors")
    finally:
        if not closed:
            root.destroy()


if __name__ == "__main__":
    raise SystemExit(_exercise_close())
