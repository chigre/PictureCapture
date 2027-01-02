"""Native classic color snapshots preserve cget/light-restore semantics."""
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.ui import appearance
from picture_capture.ui.widgets.vertical_word import VerticalWordText


def legacy(widget, *, is_ttk):
    candidates = ("foreground",) if is_ttk else appearance._CLASSIC_COLOR_OPTIONS
    keys = set(widget.keys())
    result = {}
    for key in candidates:
        if key in keys:
            value = widget.cget(key)
            if not is_ttk or str(value or "").strip():
                result[key] = value
    return result


@pytest.mark.parametrize("widget_type", [
    tk.Entry, tk.Text, VerticalWordText, tk.Label, tk.Button,
    tk.Canvas, tk.Spinbox, tk.Listbox, ttk.Label, ttk.Entry,
])
def test_native_configure_snapshot_matches_cget_and_roundtrip(create_native_tk, monkeypatch, widget_type):
    root = create_native_tk()
    root.withdraw()
    try:
        first, second = widget_type(root), widget_type(root)
        for widget in (first, second):
            for option, value in (("background", "#a7b5cf"), ("foreground", "#731822"),
                                  ("highlightbackground", "#A0b4f6"),
                                  ("highlightcolor", "navy"), ("selectbackground", "#c2d1e5")):
                if option in widget.keys():
                    widget.configure(**{option: value})
        is_ttk = isinstance(first, ttk.Widget)
        expected = legacy(first, is_ttk=is_ttk)
        captured = appearance._capture_light_theme_options(first, is_ttk=is_ttk)
        assert list(captured) == list(expected)
        assert {k: (type(v), str(v)) for k, v in captured.items()} == {
            k: (type(v), str(v)) for k, v in expected.items()
        }
        owner = appearance._capture_light_theme_options
        for mode in ("dark", "dark", "light", "dark", "light"):
            appearance.apply_classic_widget_appearance(first, mode)
            with monkeypatch.context() as patch:
                patch.setattr(appearance, "_capture_light_theme_options", legacy)
                appearance.apply_classic_widget_appearance(second, mode)
            assert appearance._capture_light_theme_options is owner
            assert {k: str(first.cget(k)) for k in expected} == {
                k: str(second.cget(k)) for k in expected}
        assert {k: str(first.cget(k)) for k in expected} == {k: str(v) for k, v in expected.items()}
    finally:
        root.destroy()


def test_custom_or_overridden_color_queries_keep_individual_reads(create_native_tk, monkeypatch):
    root = create_native_tk()
    root.withdraw()
    try:
        native = tk.Entry(root)
        calls = []
        old = tk.Entry.cget
        with monkeypatch.context() as patch:
            patch.setattr(tk.Entry, "cget", lambda widget, key: calls.append(key) or old(widget, key))
            assert appearance._capture_light_theme_options(native, is_ttk=False) == legacy(native, is_ttk=False)
        assert calls.count("background") == 2

        class Custom(tk.Label):
            def cget(self, key):
                if key == "foreground":
                    return "navy"
                return super().cget(key)

        custom = Custom(root)
        assert appearance._capture_light_theme_options(custom, is_ttk=False)["foreground"] == "navy"
    finally:
        root.destroy()



def test_native_color_capture_uses_one_tcl_configure_query(create_native_tk):
    root = create_native_tk()
    root.withdraw()
    try:
        widget = VerticalWordText(root)
        commands = []
        token = root.register(lambda command, _: commands.append(root.tk.splitlist(command)[1:]))
        root.tk.call("trace", "add", "execution", widget._w, "enter", token)
        try:
            appearance._capture_light_theme_options(widget, is_ttk=False)
        finally:
            root.tk.call("trace", "remove", "execution", widget._w, "enter", token)
            root.deletecommand(token)
        assert commands == [("configure",)]
    finally:
        root.destroy()
