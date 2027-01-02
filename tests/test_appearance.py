from pathlib import Path
from types import SimpleNamespace
import tkinter as tk

import pytest

from PIL import Image

from picture_capture.ui.appearance import (
    _dark_option_value,
    _gsettings_color_scheme,
    _kde_color_scheme_from_text,
    _portal_color_scheme,
    _windows_theme_from_registry_value,
    appearance_palette,
    apply_native_titlebar_appearance,
    detect_system_appearance_mode,
    normalize_appearance_mode,
    normalize_appearance_preference,
    resolve_appearance_mode,
    themed_display_image,
)


ROOT = Path(__file__).resolve().parents[1]


def test_appearance_preference_and_render_mode_are_separate() -> None:
    assert normalize_appearance_preference("dark") == "dark"
    assert normalize_appearance_preference(" LIGHT ") == "light"
    assert normalize_appearance_preference("system") == "system"
    assert normalize_appearance_preference(None) == "light"
    assert normalize_appearance_mode("dark") == "dark"
    assert normalize_appearance_mode("system") == "light"
    assert resolve_appearance_mode("system", system_mode="dark") == "dark"
    assert resolve_appearance_mode("system", system_mode="light") == "light"


def test_cross_platform_system_theme_parsers(monkeypatch) -> None:
    assert _windows_theme_from_registry_value(0) == "dark"
    assert _windows_theme_from_registry_value(1) == "light"
    assert _portal_color_scheme("(<<uint32 1>>,)") == "dark"
    assert _portal_color_scheme("(<<uint32 2>>,)") == "light"
    assert _portal_color_scheme("(<<uint32 0>>,)") is None
    assert _gsettings_color_scheme("'prefer-dark'") == "dark"
    assert _gsettings_color_scheme("'prefer-light'") == "light"
    assert _kde_color_scheme_from_text("[Colors:Window]\nBackground=32,36,42\n") == "dark"
    assert _kde_color_scheme_from_text("[Colors:Window]\nBackground=242,242,242\n") == "light"

    import picture_capture.ui.appearance as appearance
    monkeypatch.setattr(
        appearance, "_run_theme_command",
        lambda args: "Dark" if args and args[0] == "defaults" else "",
    )
    assert detect_system_appearance_mode(platform="darwin") == "dark"
    monkeypatch.setattr(
        appearance, "_run_theme_command",
        lambda args: "'prefer-dark'" if args[:2] == ("gsettings", "get") else "",
    )
    assert detect_system_appearance_mode(platform="linux") == "dark"


def test_dark_display_transform_preserves_source_and_reverses_paper_contrast(monkeypatch) -> None:
    source = Image.new("RGB", (3, 1))
    source.putdata([(255, 255, 255), (0, 0, 0), (255, 0, 0)])
    before = [source.getpixel((x, 0)) for x in range(3)]
    # A same-mode RGB conversion copies the entire source page unnecessarily.
    original_convert = Image.Image.convert

    def convert(image, mode=None, *args, **kwargs):
        assert not (image is source and mode == "RGB")
        return original_convert(image, mode, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "convert", convert)
    # Both dark-mode lookup tables are fixed and must be reused on each crop.
    tables = []
    original_point = Image.Image.point

    def point(image, lut, *args, **kwargs):
        tables.append(lut)
        return original_point(image, lut, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "point", point)
    rendered = themed_display_image(source, "dark")
    with themed_display_image(source, "dark") as again:
        assert again.tobytes() == rendered.tobytes()
    assert len(tables) == 4
    assert tables[0] is tables[2] and tables[1] is tables[3]
    assert all(isinstance(table, tuple) and len(table) == 256 for table in tables)
    assert tables[0] == tuple(max(0, min(255, 232 - round(204 * level / 255))) for level in range(256))
    assert tables[1] == tuple(max(64, 255 - round(191 * level / 255)) for level in range(256))

    assert [source.getpixel((x, 0)) for x in range(3)] == before
    assert rendered is not source
    white_paper, black_print, red_ink = [rendered.getpixel((x, 0)) for x in range(3)]
    assert max(white_paper) <= 40
    assert min(black_print) >= 220
    # Saturated artwork keeps its hue identity instead of becoming a cyan
    # photographic negative.
    assert red_ink[0] > red_ink[1] + 100
    assert red_ink[0] > red_ink[2] + 100


def test_dark_display_transform_preserves_alpha() -> None:
    source = Image.new("RGBA", (2, 1))
    source.putdata([(255, 255, 255, 17), (0, 0, 0, 231)])

    rendered = themed_display_image(source, "dark")

    assert rendered.mode == "RGBA"
    assert [rendered.getpixel((x, 0))[3] for x in range(2)] == [17, 231]
    assert [source.getpixel((x, 0))[3] for x in range(2)] == [17, 231]


def test_light_display_path_is_zero_copy() -> None:
    source = Image.new("RGB", (2, 2), "white")
    assert themed_display_image(source, "light") is source


def test_dark_palette_has_clear_text_background_separation() -> None:
    palette = appearance_palette("dark")

    def luminance(hex_color: str) -> float:
        rgb = tuple(int(hex_color[index:index + 2], 16) / 255.0 for index in (1, 3, 5))
        return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

    assert luminance(palette["text"]) - luminance(palette["surface"]) > 0.60
    assert luminance(palette["input_fg"]) - luminance(palette["input_bg"]) > 0.65
    assert luminance(palette["review_present_bg"]) < 0.35
    assert luminance(palette["review_absent_bg"]) < 0.35
    assert luminance(palette["review_membership_fg"]) - luminance(palette["review_present_bg"]) > 0.45


def test_classic_spinbox_state_surfaces_use_dark_input_and_button_colors() -> None:
    class FakeWidget:
        @staticmethod
        def winfo_rgb(value: str) -> tuple[int, int, int]:
            text = value.lstrip("#")
            return tuple(int(text[index:index + 2], 16) * 257 for index in (0, 2, 4))

    widget = FakeWidget()
    palette = appearance_palette("dark")

    assert _dark_option_value(
        widget, "disabledbackground", "#ffffff",
        widget_class="Spinbox", palette=palette,
    ) == palette["input_bg"]
    assert _dark_option_value(
        widget, "readonlybackground", "#ffffff",
        widget_class="Spinbox", palette=palette,
    ) == palette["input_bg"]
    assert _dark_option_value(
        widget, "buttonbackground", "#f0f0f0",
        widget_class="Spinbox", palette=palette,
    ) == palette["button"]


def test_native_titlebar_helper_is_safe_off_windows(monkeypatch) -> None:
    import picture_capture.ui.appearance as appearance

    class UnexpectedWindowAccess:
        def __getattr__(self, name: str):
            raise AssertionError(f"native window should not be touched off Windows: {name}")

    monkeypatch.setattr(appearance.sys, "platform", "linux")
    apply_native_titlebar_appearance(UnexpectedWindowAccess(), "dark")


def test_dark_mode_is_integrated_without_changing_project_image_semantics() -> None:
    app_source = (ROOT / "src/picture_capture/app.py").read_text(encoding="utf-8")
    project_session = (ROOT / "src/picture_capture/ui/project_session_workflow.py").read_text(encoding="utf-8")
    review_source = (ROOT / "src/picture_capture/ui/review_workspace_workflow.py").read_text(encoding="utf-8")
    session_source = (
        ROOT / "src/picture_capture/ui/controllers/session.py"
    ).read_text(encoding="utf-8")
    settings_help_source = (
        ROOT / "src/picture_capture/ui/settings/help.py"
    ).read_text(encoding="utf-8")
    guide_source = (
        ROOT / "src/picture_capture/ui/dialogs/usage_guide.py"
    ).read_text(encoding="utf-8")
    profile_source = (ROOT / "src/picture_capture/profile/setup.py").read_text(encoding="utf-8")

    assert '"appearance_mode": app.appearance_preference' in session_source
    assert '"system": "跟随系统"' in app_source
    assert "def _poll_system_appearance(" in app_source
    theme_owner = (ROOT / "src/picture_capture/ui/main_appearance_policy.py").read_text(encoding="utf-8")
    assert '"system-appearance-detect"' in theme_owner
    assert '"_pc_appearance_map_pending"' in theme_owner
    assert "if getattr(widget, \"_pc_appearance_map_pending\", False):" in theme_owner
    cache_owner = (ROOT / "src/picture_capture/ui/main_display_cache.py").read_text(encoding="utf-8")
    assert "_main_display_cache._get_cached_display_photo(" in app_source
    assert 'key = (id(self.image), int(size[0]), int(size[1]), binary, self.appearance_mode)' in cache_owner
    assert 'themed = themed_display_image(resized, self.appearance_mode)' in cache_owner
    assert 'self.photo = ImageTk.PhotoImage(themed)' in cache_owner
    # Both the direct native-dark branch and the ordinary theme path must
    # prepare display-only pixels before constructing a Tk photo.
    ordinary = cache_owner.index('themed = themed_display_image(resized, self.appearance_mode)')
    assert ordinary < cache_owner.index('self.photo = ImageTk.PhotoImage(themed)', ordinary)
    direct = cache_owner.index('with closing(prepare_page_display(')
    assert direct < cache_owner.index('self.photo = ImageTk.PhotoImage(themed)', direct) < ordinary
    assert 'theme=themed_display_image' in cache_owner[direct:ordinary]
    assert 'normalize_appearance_mode(preloaded.get("appearance_mode")) == self.appearance_mode' in project_session
    assert 'appearance_mode = self.appearance_mode' in project_session
    assert 'self._recent_projects_rebuild = rebuild' in project_session
    assert 'getattr(event, "widget", None) is not dialog' in project_session
    theme_owner = (ROOT / "src/picture_capture/ui/main_appearance_policy.py").read_text(encoding="utf-8")
    assert "_main_appearance_policy.configure_global_appearance(" in app_source
    assert '"*TCombobox*Listbox.background"' in theme_owner
    assert '"*TCombobox*Listbox.selectBackground"' in theme_owner
    assert 'apply_native_titlebar_appearance(root, self.appearance_mode)' in theme_owner
    assert 'if isinstance(widget, tk.Toplevel)' in theme_owner
    overlay = (ROOT / "src/picture_capture/ui/entry_overlay_builder.py").read_text(encoding="utf-8")
    shared = (ROOT / "src/picture_capture/ui/overlay_delete_button.py").read_text(encoding="utf-8")
    assert 'button._pc_skip_classic_appearance = True' in shared
    assert 'create_overlay_delete_button(' in overlay
    assert 'activebackground=colors["accent_soft"]' in guide_source
    assert 'highlightthickness=0, takefocus=False' in guide_source
    assert 'self.parent_app._apply_current_appearance(self)' in guide_source
    assert 'word_list_default_fg = palette["input_fg"]' in review_source
    assert 'background="#d9d9d9", foreground="#111827"' in review_source
    assert 'editor_frame._pc_skip_classic_appearance = True' in review_source
    focused_source = (ROOT / "src/picture_capture/ui/focused_filter_workflow.py").read_text(encoding="utf-8")
    focused_rows = (ROOT / "src/picture_capture/ui/focused_row_paint.py").read_text(encoding="utf-8")
    assert "paint_focused_rows(self, deps, targets, crops, font_spec, reference_words)" in focused_source
    assert 'editor._pc_skip_classic_appearance = True' in focused_rows
    assert 'palette["review_present_bg"]' in review_source
    assert 'palette["review_absent_bg"]' in review_source
    assert 'palette["review_membership_fg"]' in review_source
    assert 'self._apply_current_appearance(dialog)' in project_session
    review_crop = (ROOT / "src/picture_capture/ui/review_crop_actions.py").read_text(encoding="utf-8")
    assert 'themed_display_image(crop, self.parent.appearance_mode)' in review_crop
    assert 'themed_display_image(rendered, dialog.parent.appearance_mode)' in settings_help_source
    # The preview and thumbnail rendering implementations now live in canonical UI owners.
    thumbnail_owner = (ROOT / "src/picture_capture/profile/wizard_sample_thumbnails.py").read_text(encoding="utf-8")
    assert "_wizard_sample_thumbnails.render_sample_thumbnail_slot(" in profile_source
    assert "themed_display_image(" in thumbnail_owner
    preview_owner = (ROOT / "src/picture_capture/profile/wizard_template_preview.py").read_text(encoding="utf-8")
    assert "_wizard_template_preview.refresh_template_preview(" in profile_source
    assert 'preview, getattr(self.parent, "appearance_mode", "light")' in preview_owner
    validation_visuals = (ROOT / "src/picture_capture/profile/wizard_validation_visuals.py").read_text(encoding="utf-8")
    assert "_wizard_validation_visuals.render_validation_result(" in profile_source
    assert 'display, getattr(self.parent, "appearance_mode", "light")' in validation_visuals


def test_destroyed_toplevel_is_ignored_by_delayed_appearance_callback(monkeypatch) -> None:
    """Map callbacks queued for tooltips must not access deleted Tcl windows."""
    from picture_capture import app as app_module

    class VanishingWindow(tk.Toplevel):
        # No interpreter required: simulate Tk's disappearing window path.
        def __init__(self, alive: bool = True) -> None:
            self.alive = alive
            self.callback = None
            self._pc_appearance_map_pending = False

        def winfo_exists(self) -> int:
            return int(self.alive)

        def winfo_children(self):
            if not self.alive:
                raise tk.TclError("bad window path name .!button.!toplevel")
            return []

        def after_idle(self, callback):
            self.callback = callback
            return "idle-job"

    themed = []
    monkeypatch.setattr(app_module, "apply_classic_widget_appearance",
                        lambda widget, mode: themed.append(("classic", widget)))
    monkeypatch.setattr(app_module, "apply_native_titlebar_appearance",
                        lambda widget, mode: themed.append(("native", widget)))
    root = SimpleNamespace(appearance_mode="dark")
    window = VanishingWindow()
    # The callback must belong to the Toplevel itself (not the main window).
    caller = SimpleNamespace(
        _apply_current_appearance=lambda widget:
        app_module.PictureCaptureApp._apply_current_appearance(root, widget),
    )
    app_module.PictureCaptureApp._appearance_toplevel_mapped(
        caller, SimpleNamespace(widget=window),
    )
    assert callable(window.callback)
    assert window._pc_appearance_map_pending is True
    window.alive = False
    window.callback()
    assert window._pc_appearance_map_pending is False
    assert themed == []
    # No new callback should be installed for a window already destroyed.
    window.callback = None
    app_module.PictureCaptureApp._appearance_toplevel_mapped(
        caller, SimpleNamespace(widget=window),
    )
    assert window.callback is None


def test_toplevel_destroyed_between_theme_and_child_walk_is_safe(monkeypatch) -> None:
    """winfo_children can raise even after a successful winfo_exists check."""
    from picture_capture import app as app_module

    class DisappearingDuringTheme(tk.Toplevel):
        def __init__(self) -> None:
            self.alive = True

        def winfo_exists(self) -> int:
            return int(self.alive)

        def winfo_children(self):
            raise tk.TclError("bad window path name .!frame.!button.!toplevel")

    window = DisappearingDuringTheme()
    calls = []
    monkeypatch.setattr(app_module, "apply_classic_widget_appearance",
                        lambda widget, mode: calls.append("classic"))
    monkeypatch.setattr(app_module, "apply_native_titlebar_appearance",
                        lambda widget, mode: calls.append("native"))
    app_module.PictureCaptureApp._apply_current_appearance(
        SimpleNamespace(appearance_mode="light"), window,
    )
    assert calls == ["classic", "native"]


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "LA", "P"])
@pytest.mark.parametrize("failure", [False, True])
def test_dark_transform_releases_private_pixel_buffers_with_exact_parity(monkeypatch, mode, failure):
    from picture_capture.ui import appearance as owner
    from contextlib import ExitStack, closing

    with ExitStack() as fixtures:
        rgb = fixtures.enter_context(closing(Image.new("RGB", (9, 7))))
        rgb.putdata([(i * 13 % 256, i * 29 % 256, i * 47 % 256)
                     for i in range(63)])
        source = fixtures.enter_context(closing(rgb.convert(mode)))
        if mode in ("RGBA", "LA"):
            alpha = fixtures.enter_context(closing(Image.new("L", source.size)))
            alpha.putdata([i * 19 % 256 for i in range(63)])
            source.putalpha(alpha)
        original = source.tobytes()

        # Independent pre-refactor pixel formula.
        a = source.getchannel("A") if "A" in source.getbands() else None
        h, s, v = source.convert("RGB").convert("HSV").split()
        rev = v.point(owner._DARK_REVERSED_VALUE)
        strength = s.point(owner._DARK_REVERSAL_STRENGTH)
        expected = Image.merge("HSV", (h, s, Image.composite(rev, v, strength))).convert("RGB")
        if a is not None:
            expected.putalpha(a)
            a.close()
        expected_bytes, expected_mode = expected.tobytes(), expected.mode
        for temp in (h, s, v, rev, strength, expected):
            temp.close()

        owned = []
        def track(original_func):
            def call(*args, **kwargs):
                result = original_func(*args, **kwargs)
                for value in result if isinstance(result, tuple) else (result,):
                    if isinstance(value, Image.Image) and value is not source:
                        owned.append(value)
                return result
            return call

        for name in ("convert", "split", "point", "getchannel"):
            monkeypatch.setattr(Image.Image, name, track(getattr(Image.Image, name)))
        monkeypatch.setattr(Image, "composite", track(Image.composite))
        if failure:
            def fail(*args, **kwargs):
                raise RuntimeError("synthetic merge failure")
            monkeypatch.setattr(Image, "merge", fail)
            with pytest.raises(RuntimeError, match="synthetic merge failure"):
                owner.themed_display_image(source, "dark")
            rendered = None
        else:
            monkeypatch.setattr(Image, "merge", track(Image.merge))
            rendered = owner.themed_display_image(source, "dark")
            assert rendered.mode == expected_mode and rendered.tobytes() == expected_bytes
        try:
            assert owned
            for temp in owned:
                if temp is not rendered:
                    with pytest.raises(ValueError):
                        temp.getpixel((0, 0))
            assert source.tobytes() == original
        finally:
            if rendered is not None:
                rendered.close()
