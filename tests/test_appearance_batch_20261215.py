"""Apply widget colors in one command without losing error isolation."""
import tkinter as tk

import pytest

from picture_capture.ui import appearance


class Widget:
    def __init__(self, *, invalid=False):
        self.options = {"background": "white", "foreground": "black"}
        self.calls = []
        self.invalid = invalid

    def configure(self, **options):
        self.calls.append(dict(options))
        for key, value in options.items():
            if key == "invalid" and self.invalid:
                raise tk.TclError("invalid color option")
            self.options[key] = value


@pytest.mark.parametrize("invalid", [False, True])
def test_batched_color_configuration_preserves_valid_options(invalid):
    widget = Widget(invalid=invalid)
    options = {"background": "blue", "invalid": "red", "foreground": "yellow"}
    appearance._configure_appearance_options(widget, options)
    assert widget.options["background"] == "blue"
    assert widget.options["foreground"] == "yellow"
    assert widget.calls[0] == options
    assert len(widget.calls) == (4 if invalid else 1)
    assert ("invalid" in widget.options) is not invalid


def test_empty_color_configuration_does_not_query_widget():
    widget = Widget()
    appearance._configure_appearance_options(widget, {})
    assert widget.calls == []
