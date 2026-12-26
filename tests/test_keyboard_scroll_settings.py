"""Keyboard scrolling stays scoped, configurable and persistent."""
from types import SimpleNamespace as NS
import pytest

from picture_capture.models import AppSettings
from picture_capture.ui.keyboard_scroll import scroll_key, install_canvas_scroll_keys, install_review_page_keys
from picture_capture.ui.settings import schema, lifecycle


class Widget:
    def __init__(self, master=None, kind="Frame"):
        self.master, self.kind = master, kind
        self.bindings = {}
        self.moves = []
        self.focused = False
    def bind(self, sequence, callback, add=None):
        self.bindings[sequence] = callback
    def configure(self, **kwargs):
        self.options = kwargs
    def focus_set(self):
        self.focused = True
    def yview_scroll(self, count, kind):
        self.moves.append((count, kind))
    def winfo_class(self):
        return self.kind


@pytest.mark.parametrize("workspace", ["main", "review"])
@pytest.mark.parametrize("mode, expected", [
    ("both", [(-4, "units"), (4, "units"), (-1, "pages"), (1, "pages")]),
    ("arrows", [(-4, "units"), (4, "units")]),
    ("pages", [(-1, "pages"), (1, "pages")]),
    ("off", []),
])
def test_keyboard_scroll_modes(workspace, mode, expected):
    canvas = Widget()
    settings = AppSettings(keyboard_scroll_units=4)
    setattr(settings, f"keyboard_scroll_{workspace}_mode", mode)
    for key in ("Up", "Down", "Prior", "Next"):
        scroll_key(canvas, settings, workspace, key)
        assert scroll_key(canvas, settings, workspace, key, state=0x0004) is None
    assert canvas.moves == expected


def test_local_bindings_read_live_settings_and_focus_without_marker_action():
    canvas = Widget()
    holder = NS(settings=AppSettings())
    install_canvas_scroll_keys(canvas, lambda: holder.settings, workspace="main")
    assert canvas.options["takefocus"] is True
    assert canvas.bindings["<Button-2>"](NS()) == "break"
    assert canvas.focused
    assert canvas.bindings["<KeyPress-Down>"](NS(state=0)) == "break"
    holder.settings = AppSettings(keyboard_scroll_main_mode="off")
    assert canvas.bindings["<KeyPress-Down>"](NS(state=0)) is None
    assert canvas.moves == [(3, "units")]


def test_review_page_keys_do_not_intercept_arrows_or_reference_list():
    window = Widget()
    rows = Widget(window)
    canvas = Widget(window)
    editor = Widget(rows, "TEntry")
    outside = Widget(window, "TEntry")
    text = Widget(rows, "Text")
    settings = AppSettings()
    install_review_page_keys(window, rows, canvas, lambda: settings)
    assert "<KeyPress-Up>" not in window.bindings
    down = window.bindings["<KeyPress-Next>"]
    assert down(NS(widget=editor, state=0)) == "break"
    for widget in (outside, canvas, text):
        assert down(NS(widget=widget, state=0)) is None
    assert canvas.moves == [(1, "pages")]


def test_new_settings_schema_and_roundtrip(tmp_path):
    names = {name for _, name, _ in schema.FIELDS}
    assert {"ordinary_compound_head_min_height_ratio", "ordinary_compound_head_lane_width_ratio",
            "keyboard_scroll_main_mode", "keyboard_scroll_review_mode", "keyboard_scroll_units"} <= names
    settings = AppSettings(keyboard_scroll_main_mode="arrows",
                           keyboard_scroll_review_mode="pages", keyboard_scroll_units=5,
                           ordinary_compound_head_min_height_ratio=1.5,
                           ordinary_compound_head_lane_width_ratio=1.9)
    path = tmp_path / "settings.json"
    settings.to_json(path)
    restored = AppSettings.from_json(path)
    assert restored.keyboard_scroll_main_mode == "arrows"
    assert restored.keyboard_scroll_review_mode == "pages"
    assert restored.keyboard_scroll_units == 5
    assert restored.ordinary_compound_head_min_height_ratio == 1.5
    assert restored.ordinary_compound_head_lane_width_ratio == 1.9
    for name, value in (("keyboard_scroll_units", "2.5"),
                        ("ordinary_compound_head_min_height_ratio", "nan"),
                        ("ordinary_compound_head_lane_width_ratio", "2.3")):
        with pytest.raises(ValueError):
            lifecycle.validate_compound_and_keyboard_controls({name: NS(get=lambda: value)})
