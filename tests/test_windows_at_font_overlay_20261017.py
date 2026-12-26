"""Windows GDI @-vertical font faces must never rotate CJK words in Tk editors."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from picture_capture.ui import compat as ui_compat


@pytest.mark.parametrize("saved,expected", [
    ("@SimSun", "SimSun"),
    (" @Microsoft JhengHei ", "Microsoft JhengHei"),
    ("@@MingLiU", "MingLiU"),
    ("SimSun", "SimSun"),
    ("自动（系统推荐）", ui_compat.AUTO_FONT_FAMILY),
])
def test_legacy_at_fonts_are_canonicalized_to_horizontal_font_family(saved, expected):
    assert ui_compat.normalize_content_font_setting(saved) == expected


def test_resolver_never_chooses_at_vertical_faces_from_windows(monkeypatch):
    monkeypatch.setattr(
        ui_compat.tkfont, "families",
        lambda widget: ("@SimSun", "SimSun", "@MingLiU", "MingLiU", "Arial"),
    )
    sentinel = SimpleNamespace(actual=lambda name: "@SimSun")
    monkeypatch.setattr(
        ui_compat.tkfont, "nametofont", lambda name, **kwargs: sentinel,
    )
    for configured, expected in (("@SimSun", "SimSun"), ("@MingLiU", "MingLiU")):
        assert ui_compat.resolve_content_font_family(
            object(), configured, "chi_tra",
        ) == expected
    assert ui_compat.preferred_font_family(
        object(), ["@SimSun", "@MingLiU"],
    ) == "SimSun"


def test_vertical_only_face_is_never_passed_to_tk_as_at_font(monkeypatch):
    monkeypatch.setattr(ui_compat.tkfont, "families", lambda widget: ("@SimSun",))
    sentinel = SimpleNamespace(actual=lambda name: "@SimSun")
    monkeypatch.setattr(ui_compat.tkfont, "nametofont", lambda name, **kwargs: sentinel)
    assert not ui_compat.resolve_content_font_family(
        object(), "@SimSun", "chi_tra",
    ).startswith("@")


def test_both_font_menus_hide_windows_at_faces():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src" / "picture_capture"
    compact = (root / "ui" / "compact_display_menu.py").read_text(encoding="utf-8")
    settings = (root / "app.py").read_text(encoding="utf-8")
    assert 'if not f.startswith("@")' in compact
    form = (root / "ui/settings/field_form_runtime.py").read_text(encoding="utf-8")
    assert "_settings_field_form.setting_widget(" in settings
    assert 'if not f.startswith("@")' in form


def test_horizontal_entry_widget_remains_selected_from_reading_mode():
    from pathlib import Path
    src = (
        Path(__file__).resolve().parents[1]
        / "src" / "picture_capture" / "ui" / "entry_overlay_builder.py"
    ).read_text(encoding="utf-8")
    assert 'horizontal = self.settings.layout_writing_mode == "horizontal-tb"' in src
    assert "if horizontal:\n        editor = tk.Entry(" in src
    assert "editor_font = _entry_font_spec(" in src


def test_font_inventory_reused_only_for_current_widget_and_render_scope(monkeypatch):
    calls = []
    families = ["@SimSun", "SimSun", "Arial"]
    def inventory(widget):
        calls.append(widget)
        return tuple(families)

    monkeypatch.setattr(ui_compat.tkfont, "families", inventory)
    canvas, other = object(), object()
    with ui_compat.font_inventory_scope():
        for _ in range(100):
            assert ui_compat.preferred_font_family(canvas, ["SimSun"]) == "SimSun"
            assert ui_compat.preferred_font_family(canvas, ["Arial"]) == "Arial"
        assert ui_compat.preferred_font_family(other, ["Arial"]) == "Arial"
        assert calls == [canvas, other]
    families[:] = ["NewFont"]
    with ui_compat.font_inventory_scope():
        assert ui_compat.preferred_font_family(canvas, ["NewFont"]) == "NewFont"
    assert calls == [canvas, other, canvas]


def test_font_inventory_scope_resets_after_exception_and_nested_render(monkeypatch):
    calls = []
    def inventory(widget):
        calls.append(widget)
        return ("Arial",)
    monkeypatch.setattr(ui_compat.tkfont, "families", inventory)
    canvas = object()
    with pytest.raises(RuntimeError):
        with ui_compat.font_inventory_scope():
            ui_compat.preferred_font_family(canvas, ["Arial"])
            with ui_compat.font_inventory_scope():
                ui_compat.preferred_font_family(canvas, ["Arial"])
            ui_compat.preferred_font_family(canvas, ["Arial"])
            raise RuntimeError("render aborted")
    ui_compat.preferred_font_family(canvas, ["Arial"])
    assert calls == [canvas, canvas, canvas]


def test_failed_font_inventory_does_not_poison_scope(monkeypatch):
    calls = []
    def inventory(widget):
        calls.append(widget)
        if len(calls) == 1:
            raise ui_compat.tk.TclError("transient font query")
        return ("Arial",)
    monkeypatch.setattr(ui_compat.tkfont, "families", inventory)
    monkeypatch.setattr(ui_compat.tkfont, "nametofont",
                        lambda *a, **kw: SimpleNamespace(actual=lambda _: "Fallback"))
    canvas = object()
    with ui_compat.font_inventory_scope():
        assert ui_compat.preferred_font_family(canvas, ["Arial"]) == "Fallback"
        assert ui_compat.preferred_font_family(canvas, ["Arial"]) == "Arial"
        assert ui_compat.preferred_font_family(canvas, ["Arial"]) == "Arial"
    assert calls == [canvas, canvas]


def test_native_font_inventory_shares_interpreter_only_within_render_scope():
    import tkinter as tk
    from tkinter import font
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("native display unavailable")
    try:
        first, second = tk.Frame(root), tk.Frame(root)
        expected = {name.casefold(): name for name in font.families(first)
                    if not name.startswith("@")}
        with ui_compat.font_inventory_scope():
            one = ui_compat._available_font_families(first)
            two = ui_compat._available_font_families(second)
            assert one == expected and one is two
        with ui_compat.font_inventory_scope():
            three = ui_compat._available_font_families(second)
            assert three == expected and three is not one
    finally:
        root.destroy()
