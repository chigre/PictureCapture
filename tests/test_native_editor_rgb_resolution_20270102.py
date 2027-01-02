"""Pass-local native editor RGB observations preserve Tk color contexts."""
import tkinter as tk

import pytest

from picture_capture.ui import appearance as owner
from picture_capture.ui.widgets.vertical_word import VerticalWordText


def _colors(widget):
    return {key: widget.cget(key) for key in owner._CLASSIC_COLOR_OPTIONS
            if key in widget.keys()}


def test_native_literal_siblings_resolve_once_per_canvas_and_symbolic_per_widget(create_native_tk):
    mode = "dark"
    root = create_native_tk()
    root.withdraw()
    try:
        first, second = tk.Canvas(root), tk.Canvas(root)
        widgets = [tk.Entry(first), VerticalWordText(first), tk.Entry(second),
                   VerticalWordText(second)]
        for widget in widgets:
            widget.configure(background="#13579b", highlightbackground="#13579b",
                             foreground="navy", highlightcolor="navy")
        original = {str(w): _colors(w) for w in widgets}
        palette = owner.appearance_palette(mode)
        expected = {str(w): {
            key: owner._dark_option_value(w, key, value, widget_class=w.winfo_class(), palette=palette)
            for key, value in original[str(w)].items()
        } for w in widgets}
        commands = []

        def observe(command, _):
            parts = root.tk.splitlist(command)
            if len(parts) == 4 and parts[:2] == ("winfo", "rgb"):
                commands.append(parts[2:])
        token = root.register(observe)
        root.tk.call("trace", "add", "execution", "winfo", "enter", token)
        try:
            owner.apply_classic_widget_appearance(root, mode)
            literal = [path for path, value in commands if value == "#13579b"]
            symbolic = [path for path, value in commands if value == "navy"]
            # A native observation is shared inside each exact Canvas
            # context, not across separate parents or symbolic names.
            expected_literal_count = sum(1 if p.winfo_visual() == "truecolor"
                                         and p.winfo_depth() >= 24 else 2
                                         for p in (first, second))
            assert len(literal) == expected_literal_count
            assert any(path in {str(widgets[0]), str(widgets[1])} for path in literal)
            assert any(path in {str(widgets[2]), str(widgets[3])} for path in literal)
            assert sorted(symbolic) == sorted(str(w) for w in widgets)
            for widget in widgets:
                assert {k: str(widget.cget(k)) for k in expected[str(widget)]} == {
                    k: str(v if v is not None else original[str(widget)][k])
                    for k, v in expected[str(widget)].items()}
            # Neither original values nor resolved colors may survive in
            # a traversal cache after the paint. Repeated dark re-resolves.
            commands.clear()
            owner.apply_classic_widget_appearance(root, mode)
            assert sum(value == "#13579b" for _, value in commands) == expected_literal_count
            assert sum(value == "navy" for _, value in commands) == 4
            owner.apply_classic_widget_appearance(root, "light")
            assert {str(w): _colors(w) for w in widgets} == original
        finally:
            root.tk.call("trace", "remove", "execution", "winfo", "enter", token)
            root.deletecommand(token)
    finally:
        root.destroy()


def test_actual_native_rgb_provider_override_keeps_every_color_query(create_native_tk, monkeypatch):
    root = create_native_tk()
    root.withdraw()
    try:
        canvas = tk.Canvas(root)
        widgets = [tk.Entry(canvas, bg="#13579b", highlightbackground="#13579b") for _ in range(2)]
        native = tk.Misc.winfo_rgb
        calls = []

        def contextual(widget, color):
            if color == "#13579b" and widget in widgets:
                calls.append(str(widget))
                return (65535,) * 3 if widget is widgets[0] else (0,) * 3
            return native(widget, color)

        with monkeypatch.context() as patch:
            patch.setattr(tk.Entry, "winfo_rgb", contextual)
            owner.apply_classic_widget_appearance(canvas, "dark")
        # The exact same literal has different injected RGB results. Do
        # not use any native shortcut (even within the same widget).
        assert sorted(calls) == sorted([str(widgets[0])] * 2 + [str(widgets[1])] * 2)
        # Backgrounds are both neutral for these RGBs but the pure
        # transform is still keyed by separately observed context.
        assert owner._theme_rgb_memos(widgets[0], {})[0] == {}
    finally:
        root.destroy()


def test_native_classic_symbolic_rgb_memo_does_not_cache_a_lookup_failure():
    class Widget:
        attempts = 0

        def winfo_rgb(self, text):
            self.attempts += 1
            if self.attempts == 1:
                raise tk.TclError("transient unavailable color")
            return 65535, 0, 0

    widget = Widget()
    resolved = {}
    palette = owner.appearance_palette("dark")
    kwargs = dict(widget_class="Entry", palette=palette, rgb_memo=resolved)
    assert owner._dark_option_value(widget, "foreground", "symbolic", **kwargs) is None
    assert resolved == {}
    assert owner._dark_option_value(widget, "foreground", "symbolic", **kwargs) is not None
    assert owner._dark_option_value(widget, "highlightcolor", "symbolic", **kwargs) is not None
    assert widget.attempts == 2



def test_low_depth_or_alternate_visual_keeps_rgb_observations_widget_local(
        create_native_tk, monkeypatch):
    root = create_native_tk()
    root.withdraw()
    try:
        canvas = tk.Canvas(root)
        first, second = tk.Entry(canvas), VerticalWordText(canvas)
        siblings = {}
        with monkeypatch.context() as patch:
            patch.setattr(tk.Canvas, "winfo_depth", lambda self: 16)
            local_a, shared_a = owner._theme_rgb_memos(first, siblings)
            local_b, shared_b = owner._theme_rgb_memos(second, siblings)
        assert shared_a is shared_b is None
        assert local_a == local_b == {} and local_a is not local_b
    finally:
        root.destroy()
