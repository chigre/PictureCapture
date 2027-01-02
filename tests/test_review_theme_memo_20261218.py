"""Pass-local theme memo preserves native color resolution and exact restoration."""
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.ui import appearance as owner


@pytest.mark.parametrize('widget_class', ['Entry', 'Button', 'Spinbox', 'Canvas', 'Listbox'])
@pytest.mark.parametrize('color', ['#f4f4f4', '#db7b7b', '#8b1a1a', '#171c21', 'black', 'white'])
def test_theme_memo_matches_uncached_option(widget_class, color):
    class Widget:
        def winfo_rgb(self, text):
            assert text == color
            if text == 'black':
                return (0, 0, 0)
            if text == 'white':
                return (65535,) * 3
            return tuple(int(text[i:i + 2], 16) * 257 for i in (1, 3, 5))
    widget = Widget()
    palette = owner.appearance_palette('dark')
    memo = {}
    for option in owner._CLASSIC_COLOR_OPTIONS + ('other',):
        expected = owner._dark_option_value(widget, option, color, widget_class=widget_class, palette=palette)
        assert owner._dark_option_value(widget, option, color, widget_class=widget_class,
                                        palette=palette, memo=memo) == expected
        assert owner._dark_option_value(widget, option, color, widget_class=widget_class,
                                        palette=palette, memo=memo) == expected


def test_memo_never_reuses_a_color_across_different_tk_rgb_resolutions(monkeypatch):
    calls = []
    def widget(rgb):
        return SimpleNamespace(winfo_rgb=lambda text: calls.append(text) or rgb)
    palette = owner.appearance_palette('dark')
    memo = {}
    bright = widget((65535,) * 3)
    dim = widget((0,) * 3)
    for w in (bright, dim, bright):
        expected = owner._dark_option_value(w, 'background', 'system-color', widget_class='Canvas', palette=palette)
        assert owner._dark_option_value(w, 'background', 'system-color', widget_class='Canvas',
                                        palette=palette, memo=memo) == expected
    assert len(calls) == 6 and len(memo) == 2
    assert len(set(memo.values())) == 2


def test_native_theme_reuses_calculations_and_restores_every_option(create_native_tk, monkeypatch):
    root = create_native_tk()
    try:
        root.withdraw()
        frame = tk.Frame(root)
        widgets = [tk.Button(frame, bg='#f3eeee', fg='#8b1a1a', activebackground='#f4d9d9') for _ in range(32)]
        widgets += [tk.Entry(frame, bg='#f4f4f4', fg='#303030'),
                    ttk.Label(frame, text='字', foreground='#8b1a1a'), ttk.Label(frame, text='inherit')]
        skipped = tk.Frame(frame, bg='#b3fddd')
        skipped._pc_skip_classic_appearance = True
        widgets.append(tk.Entry(skipped, bg='white'))
        palette = owner.appearance_palette('dark')
        original, expected = {}, {}
        for w in [frame, *widgets]:
            options = ('foreground',) if isinstance(w, ttk.Widget) else owner._CLASSIC_COLOR_OPTIONS
            original[w] = {name: w.cget(name) for name in options if name in w.keys()
                           and (not isinstance(w, ttk.Widget) or str(w.cget(name) or '').strip())}
            expected[w] = {name: owner._dark_option_value(w, name, value, widget_class=w.winfo_class(), palette=palette)
                           for name, value in original[w].items()}
        calls = []
        native = owner._relative_luminance
        monkeypatch.setattr(owner, '_relative_luminance', lambda rgb: calls.append(rgb) or native(rgb))
        owner.apply_classic_widget_appearance(frame, 'dark')
        assert len(calls) < sum(len(options) for options in original.values()) / 4
        assert skipped.cget('background') == '#b3fddd'
        for w, options in expected.items():
            for name, value in options.items():
                if value is not None:
                    assert str(w.cget(name)) == value
        owner.apply_classic_widget_appearance(frame, 'light')
        for w, options in original.items():
            assert {name: w.cget(name) for name in options} == options
            assert not hasattr(w, '_pc_light_theme_options')
        # A new palette/traversal must not reuse old cached values.
        changed = {**palette, 'input_bg': '#010203'}
        monkeypatch.setattr(owner, 'appearance_palette', lambda mode: changed)
        owner.apply_classic_widget_appearance(frame, 'dark')
        assert widgets[-1].cget('background') == '#010203'
    finally:
        root.destroy()
