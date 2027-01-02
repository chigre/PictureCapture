"""Linked column-relative crop width and page-ruler percent regressions."""
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk

import pytest

from PIL import Image

from picture_capture.models import AppSettings
import picture_capture.ui.crop_width_equivalence as width_link


def make_app(width=2000, column_width=800, crop_percent=10.0):
    root = tk.Tcl()
    settings = AppSettings(
        columns=2, manual_x=100, column_width=column_width,
        gutter=100, crop_width_percent=crop_percent,
    )
    app = SimpleNamespace(
        settings=settings,
        image=Image.new("RGB", (width, 120)),
        project=None,
        current_page=None,
        current_index=0,
        quick_vars={
            "crop_width_percent": tk.StringVar(master=root, value=str(crop_percent)),
            "column_width": tk.StringVar(master=root, value=str(column_width * 100 / width)),
            "manual_x": tk.StringVar(master=root, value=str(100 * 100 / width)),
            "columns": tk.StringVar(master=root, value="2"),
            "gutter": tk.StringVar(master=root, value=str(100 * 100 / width)),
        },
    )
    return root, app


def test_bidirectional_math_uses_whole_page_denominator():
    assert width_link.column_to_page_percent(5, 2000, 800) == 2
    assert width_link.page_to_column_percent(2, 2000, 800) == 5
    assert width_link.column_to_page_percent(100, 2000, 800) == 40


def test_editing_either_field_updates_the_other_not_display_marker_ratio():
    root, app = make_app()
    link = width_link.CropWidthEquivalence(app)
    assert link.page_percent_var.get() == "4"
    app.quick_vars["crop_width_percent"].set("5")
    assert link.page_percent_var.get() == "2"
    link.page_percent_var.set("3")
    assert float(app.quick_vars["crop_width_percent"].get()) == 7.5
    assert app.settings.crop_width_percent == 10  # Only the primary autosave owns persistence.
    app.image.close()


def test_page_geometry_and_column_width_changes_recompute_secondary_field():
    _root, app = make_app()
    link = width_link.CropWidthEquivalence(app)
    assert link.page_percent_var.get() == "4"
    app.quick_vars["column_width"].set("50")  # Unsaved primary quick-geometry edit.
    assert link.page_percent_var.get() == "5"
    assert app.quick_vars["crop_width_percent"].get() == "10.0"
    app.image.close()


def test_page_change_recomputes_from_current_image_when_settings_sync():
    _root, app = make_app()
    link = width_link.CropWidthEquivalence(app)
    assert link.page_percent_var.get() == "4"
    app.image.close()
    app.image = Image.new("RGB", (4000, 120))
    # load_page -> sync_quick_settings() reassigns the primary and geometry vars.
    app.quick_vars["column_width"].set("20")
    app.quick_vars["manual_x"].set("2.5")
    app.quick_vars["crop_width_percent"].set("10")
    assert link.page_percent_var.get() == "2"
    app.image.close()


def test_invalid_or_out_of_range_page_percent_never_changes_primary():
    _root, app = make_app()
    link = width_link.CropWidthEquivalence(app)
    link.page_percent_var.set("80")  # First column covers only 40% of the page.
    assert app.quick_vars["crop_width_percent"].get() == "10.0"
    link.commit_page()
    assert link.page_percent_var.get() == "4"
    link.page_percent_var.set("")
    link.commit_page()
    assert link.page_percent_var.get() == "4"
    link.page_percent_var.set("0.1")  # Less than minimum 1% of the column.
    link.commit_page()
    assert link.page_percent_var.get() == "4"
    app.image.close()


def test_current_page_layout_cache_overrides_profile_reference(monkeypatch, tmp_path):
    _root, app = make_app()
    app.project = SimpleNamespace(root=tmp_path)
    app.current_page = Path(tmp_path / "001.png")
    monkeypatch.setattr(
        width_link, "load_layout_rows_cache",
        lambda *args, **kwargs: SimpleNamespace(
            columns=[SimpleNamespace(index=0, left=100, right=960)]
        ),
    )
    link = width_link.CropWidthEquivalence(app)
    assert link.page_percent_var.get() == "4.3"
    app.quick_vars["column_width"].set("50")
    # A new (unsaved) geometry edit must not use stale cached column width.
    assert link.page_percent_var.get() == "5"
    app.image.close()


def test_no_page_then_page_open_and_first_column_clip():
    _root, app = make_app(width=2000, column_width=800)
    app.image.close()
    app.image = None
    link = width_link.CropWidthEquivalence(app)
    assert link.page_percent_var.get() == "—"
    app.image = Image.new("RGB", (2000, 120))
    app.quick_vars["crop_width_percent"].set("10")
    assert link.page_percent_var.get() == "4"
    app.settings.manual_x = 1900
    app.quick_vars["manual_x"].set("95")
    assert link.page_percent_var.get() == "0.5"
    app.image.close()


def test_link_is_ui_only_not_a_new_model_or_export_argument():
    source = (
        Path(__file__).resolve().parents[1]
        / "src/picture_capture/ui/compact_task_menus.py"
    ).read_text(encoding="utf-8")
    assert 'app._crop_width_equivalence = CropWidthEquivalence(app)' in source
    assert '"相当于整页宽(%):"' in source
    assert 'app.quick_vars["crop_width_percent"]' in source
    assert "page_width_entry" in source
    assert source.index('"切图宽度(%)"') < source.index('"相当于整页宽(%):"')


def test_full_quick_sync_recomputes_crop_equivalence_once_per_page(monkeypatch, tmp_path):
    from picture_capture.ui.quick_settings_sync import sync_quick_settings_impl

    _root, app = make_app()
    app.project = SimpleNamespace(root=tmp_path)
    app.current_page = tmp_path / "001.png"
    calls = []

    def layout_cache(project_root, page, index, settings, *, source_size):
        calls.append((page.name, source_size))
        width = 800 if page.stem == "001" else 600
        return SimpleNamespace(columns=[SimpleNamespace(left=100, right=100 + width)])

    monkeypatch.setattr(width_link, "load_layout_rows_cache", layout_cache)
    link = app._crop_width_equivalence = width_link.CropWidthEquivalence(app)
    app._refresh_quick_coordinate_labels = lambda: None
    app._quick_geometry_value = lambda name: getattr(app.settings, name)
    app._quick_geometry_edit_source = {"column_width": "pixel"}
    deps = {
        "LAYOUT_PERCENT_AXES": {"column_width", "manual_x", "gutter"},
        "_format_layout_percent": str,
        "_layout_pixels_to_percent": lambda image, name, pixels: pixels * 100 / image.width,
        "normalize_content_font_setting": str,
        "LENS_MODE_LABELS": {"off": "关"},
    }
    try:
        assert link.page_percent_var.get() == "4"
        calls.clear()
        for _ in range(20):
            sync_quick_settings_impl(app, deps=deps)
        assert calls == [("001.png", (2000, 120))] * 20
        assert not app._quick_geometry_edit_source and not app._quick_syncing
        # Same page size and primary variables, but a different persisted
        # physical column width: the derived display must still update.
        app.current_page = tmp_path / "002.png"
        app.current_index = 1
        calls.clear()
        sync_quick_settings_impl(app, deps=deps)
        assert calls == [("002.png", (2000, 120))]
        assert link.page_percent_var.get() == "3"
        calls.clear()
        app.quick_vars["crop_width_percent"].set("20")
        assert calls == [("002.png", (2000, 120))]
        assert link.page_percent_var.get() == "6"
        link.page_percent_var.set("9")
        assert float(app.quick_vars["crop_width_percent"].get()) == 30
    finally:
        app.image.close()


def test_crop_equivalence_defer_scope_nested_and_failure_safe(monkeypatch):
    import pytest

    _root, app = make_app()
    link = width_link.CropWidthEquivalence(app)
    original = link.reference
    calls = []
    def counted():
        calls.append(True)
        return original()
    monkeypatch.setattr(link, "reference", counted)
    try:
        with link.defer_refresh():
            app.quick_vars["crop_width_percent"].set("20")
            with link.defer_refresh():
                app.quick_vars["crop_width_percent"].set("30")
            assert calls == [] and link.page_percent_var.get() == "4"
        assert calls == [True] and link.page_percent_var.get() == "12"
        with pytest.raises(RuntimeError, match="sync failed"):
            with link.defer_refresh():
                app.quick_vars["crop_width_percent"].set("40")
                raise RuntimeError("sync failed")
        assert calls == [True] and link._refresh_depth == 0
        app.quick_vars["crop_width_percent"].set("50")
        assert calls == [True, True] and link.page_percent_var.get() == "20"
    finally:
        app.image.close()


def test_focusout_never_replays_stale_derived_display_into_primary(monkeypatch):
    """A new layout receipt must not change persisted crop intent on FocusOut."""
    _root, app = make_app()
    link = width_link.CropWidthEquivalence(app)
    column = [800]
    monkeypatch.setattr(link, "reference", lambda: (2000, column[0]))
    try:
        link.refresh()
        assert link.page_percent_var.get() == "4"
        column[0] = 600  # Background layout changed, no user edit.
        link.commit_page()
        assert app.quick_vars["crop_width_percent"].get() == "10.0"
        assert link.page_percent_var.get() == "3"
        # A valid user write already updates the primary synchronously.
        link.page_percent_var.set("6")
        assert app.quick_vars["crop_width_percent"].get() == "20"
        column[0] = 500  # The cache changed again before the input loses focus.
        link.commit_page()
        assert app.quick_vars["crop_width_percent"].get() == "20"
        assert link.page_percent_var.get() == "5"
        # Invalid text still returns to the canonical derived value.
        link.page_percent_var.set("999")
        link.commit_page()
        assert app.quick_vars["crop_width_percent"].get() == "20"
        assert link.page_percent_var.get() == "5"
        assert app.settings.crop_width_percent == 10.0
    finally:
        app.image.close()


def test_hidden_view_does_not_read_geometry_until_owner_reveals_it(monkeypatch):
    _root, app = make_app()
    link = width_link.CropWidthEquivalence(app)
    active = [False]
    column = [800]
    calls = []
    def reference():
        calls.append(column[0])
        return (2000, column[0])
    monkeypatch.setattr(link, "reference", reference)
    link.refresh_only_when(lambda: active[0])
    try:
        with link.defer_refresh():
            app.quick_vars["crop_width_percent"].set("20")
            app.quick_vars["column_width"].set("30")
        assert calls == [] and link.page_percent_var.get() == "4"
        column[0] = 600
        active[0] = True
        link.refresh()
        assert calls == [600] and link.page_percent_var.get() == "6"
        app.quick_vars["crop_width_percent"].set("40")
        assert calls == [600, 600] and link.page_percent_var.get() == "12"
        active[0] = False
        column[0] = 500
        link.refresh()
        assert calls == [600, 600]
        # FocusOut can be delivered during the hide transition. It must not
        # replay the old 12% page display against the new 25% column width.
        link.commit_page()
        assert calls == [600, 600, 500]
        assert app.quick_vars["crop_width_percent"].get() == "40"
        assert link.page_percent_var.get() == "10"
    finally:
        app.image.close()


@pytest.mark.parametrize("error", [TypeError, ValueError, OverflowError, OSError, RecursionError])
def test_invalid_optional_layout_hint_does_not_block_primary_settings(tmp_path, monkeypatch, error):
    _root, app = make_app()
    app.project = SimpleNamespace(root=tmp_path)
    app.current_page = tmp_path / "001.png"
    def malformed(*args, **kwargs):
        raise error("optional layout cache cannot be read")
    monkeypatch.setattr(width_link, "load_layout_rows_cache", malformed)
    try:
        link = width_link.CropWidthEquivalence(app)
        assert link.page_percent_var.get() == "4"
        link.page_percent_var.set("8")
        link.commit_page()
        assert app.quick_vars["crop_width_percent"].get() == "20"
        assert app.settings.crop_width_percent == 10
    finally:
        app.image.close()
