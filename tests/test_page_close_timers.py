"""A successful app close must drain page display timers it owns."""

import tkinter as tk

import pytest

from picture_capture.bootstrap.application import build_application
from picture_capture.ui.workspace_tools import set_sidebar_mode


def test_close_cancels_pending_page_display_callbacks(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    try:
        root = build_application().PictureCaptureApp()
    except tk.TclError as exc:
        if "display" in str(exc).lower():
            pytest.skip(str(exc))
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
