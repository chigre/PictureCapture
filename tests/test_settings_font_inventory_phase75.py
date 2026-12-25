"""Per-dialog font inventory, with a fresh inventory on a new dialog."""
from types import SimpleNamespace

from picture_capture.ui.settings.field_form_runtime import _content_font_choices


def test_font_choices_are_enumerated_once_per_dialog_not_globally():
    visits = []
    def families():
        visits.append(1)
        return ["z", "@vertical", "Alpha", "beta"]
    font = SimpleNamespace(families=families)
    first = SimpleNamespace()
    one = _content_font_choices(first, font, "auto")
    assert one == ("auto", "Alpha", "beta", "z")
    assert _content_font_choices(first, font, "auto") is one
    assert len(visits) == 1
    assert _content_font_choices(SimpleNamespace(), font, "auto") == one
    assert len(visits) == 2
