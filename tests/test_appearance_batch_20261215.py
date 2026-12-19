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


@pytest.mark.parametrize("prepared,mode,expected", [(True, "light", []),
    (False, "light", ["global", "workspace"]), (True, "dark", ["global", "workspace"])])
def test_initial_light_style_skip_keeps_all_post_build_refreshes(monkeypatch, prepared, mode, expected):
    from types import SimpleNamespace
    from picture_capture.ui import appearance_resolution as owner, workspace_tools, simple_page_controls
    calls = []
    monkeypatch.setattr(owner, "stage_main_only_editor_draft_for_view", lambda _: True)
    for module, name in ((workspace_tools, "refresh_macaron_action_buttons"),
                         (workspace_tools, "refresh_compact_header_buttons"),
                         (simple_page_controls, "refresh_compact_range_appearance")):
        monkeypatch.setattr(module, name, lambda _, name=name: calls.append(name))
    view = SimpleNamespace(appearance_mode="light", _startup_light_styles_prepared=prepared,
        _configure_global_appearance=lambda: calls.append("global"),
        _configure_main_workspace_styles=lambda: calls.append("workspace"),
        _page_thumbnails=SimpleNamespace(apply=lambda: calls.append("preview")),
        _apply_current_appearance=lambda _: calls.append("widgets"),
        _schedule_page_cell_overlay_refresh=lambda: calls.append("overlay"),
        image=None)
    deps = {"normalize_appearance_mode": appearance.normalize_appearance_mode,
            "appearance_palette": appearance.appearance_palette, "tk": tk}
    assert owner.apply_resolved_appearance(view, mode, deps=deps)
    refreshes = ["preview", "widgets", "refresh_macaron_action_buttons",
                 "refresh_compact_header_buttons", "refresh_compact_range_appearance", "overlay"]
    assert calls == expected + refreshes
    assert not hasattr(view, "_startup_light_styles_prepared")
    calls.clear()
    assert owner.apply_resolved_appearance(view, mode, deps=deps)
    assert calls == ["global", "workspace"] + refreshes


@pytest.mark.parametrize("native", [True, False])
def test_nonwindows_titlebar_skip_retains_custom_provider_traversal(monkeypatch, native):
    from types import SimpleNamespace
    from picture_capture.ui import main_appearance_policy as owner
    calls = []
    class Window:
        def winfo_exists(self):
            return True
        def winfo_children(self):
            calls.append("children")
            return []
    fake_tk = SimpleNamespace(Tk=Window, Toplevel=Window, TclError=tk.TclError)
    monkeypatch.setattr(owner.sys, "platform", "linux")
    provider = owner._NATIVE_TITLEBAR_APPEARANCE if native else lambda root, mode: calls.append("titlebar")
    owner._apply_current_appearance(SimpleNamespace(appearance_mode="light"), Window(),
        deps={"tk": fake_tk, "apply_classic_widget_appearance": lambda *a: calls.append("classic"),
              "apply_native_titlebar_appearance": provider})
    assert calls == (["classic"] if native else ["classic", "titlebar", "children"])
