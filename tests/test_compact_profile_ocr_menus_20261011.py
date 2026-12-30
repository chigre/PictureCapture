"""Compact OCR Profile and ordinary visual-evidence menu regressions."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.models import AppSettings
from picture_capture.ui import compact_headword_profile_menu as ocr
from picture_capture.ui import compact_ordinary_evidence_menu as visual
from picture_capture.ui import compact_profile_persistence as persistence
from picture_capture.ui import compact_layout_profile_menu as layout
from picture_capture.ui import workspace_tools

ROOT = Path(__file__).resolve().parents[1] / "src" / "picture_capture"


def test_menu_placement_and_profile_refresh_owner():
    groups = list(workspace_tools.TASK_GROUPS)
    labels = [group[0] for group in groups]
    assert labels.index("OCR画线设置") == labels.index("OCR参数") + 1
    assert groups[labels.index("OCR画线设置")] == (
        "OCR画线设置", "▣", "三之一、OCR画线设置",
    )
    source = Path(workspace_tools.__file__).read_text(encoding="utf-8")
    assert 'sections["三之一、OCR画线设置"] = DeferredWorkspacePanel(' in source
    assert 'build=lambda parent: build_headword_profile_menu(app, parent)' in source
    assert "section.ensure_ready()" in source
    assert "tag_popup_wheel_subtree(panel, app.workspace_tools_wheel_tag)" in source
    assert 'refresh = getattr(section, "refresh_from_settings", None)' in source

    layout_src = Path(layout.__file__).read_text(encoding="utf-8")
    first = layout_src.index('choice("profile_first_page_variant", "A/B起始页", ("A", "B"))')
    second = layout_src.index("_divider(ordinary_host)", first)
    third = layout_src.index("build_ordinary_visual_evidence(app, ordinary_host)", second)
    assert first < second < third
    assert "ordinary_visual_panel.refresh_from_settings()" in layout_src


def test_visual_evidence_reuses_profile_samples_and_dialogs():
    src = Path(visual.__file__).read_text(encoding="utf-8")
    for caption in (
        "普通模式画线：视觉词头证据", "启用大字头detector（CJK）",
        "从页面采样...", "查看/删除样本", "匹配阈值",
    ):
        assert caption in src
    assert "VisualMarkerCaptureDialog(" in src
    assert "VisualMarkerSamplesDialog(" in src
    assert "serialize_visual_marker_samples(" in src
    assert "parse_visual_marker_samples(" in src
    assert "profile_cjk_allow_single_headword" in src
    assert "0.35 <= value <= 0.95" in src


def test_ocr_profile_fields_have_single_settings_backend():
    specs = (*ocr.HEADWORD_CHECKS, *ocr.TAIL_CHECKS, *ocr.SYMBOL_CHECKS,
             *ocr.CJK_CHECKS)
    fields = [field for _label, field, _group in specs]
    fields += ["profile_entry_marker_symbols", "profile_bracket_open_symbols"]
    fields += list(ocr.NUMBER_BOUNDS)
    settings = AppSettings()
    assert len(fields) == len(set(fields))
    assert all(hasattr(settings, name) for name in fields)
    src = Path(ocr.__file__).read_text(encoding="utf-8")
    for caption in (
        "词头结构", "词后结构", "词头专属性与视觉阈值（高级）",
        "CJK单字/括号词附加条件", "使用同栏 marker lane",
        "按OCR语言排除不兼容", "独立入口标记", "括号词头起始",
    ):
        assert caption in src
    assert "panel.refresh_from_settings = refresh" in src


def test_specificity_percent_converts_to_pixels_and_ranges_are_checked():
    settings = AppSettings()
    settings.column_width = 600
    settings.paddle_left_tolerance = 30
    assert ocr.read_profile_numeric(settings, "paddle_left_tolerance") == 5.0
    assert ocr.parse_profile_numeric(settings, "paddle_left_tolerance", "7.5") == 45
    assert ocr.parse_profile_numeric(settings, "paddle_height_ratio", "1.08") == 1.08
    assert ocr.parse_profile_numeric(settings, "profile_symbol_lane_tolerance_percent", "45") == 45
    assert ocr.parse_profile_numeric(settings, "profile_cjk_right_context_width_percent", "80") == 80
    for name, invalid in (
        ("paddle_left_tolerance", "101"),
        ("profile_symbol_lane_tolerance_percent", "19"),
        ("profile_symbol_lane_tolerance_percent", "45.5"),
        ("profile_cjk_right_context_width_percent", "201"),
        ("paddle_boldness_ratio", "nan"),
        ("paddle_min_candidate_score", "13"),
    ):
        with pytest.raises(ValueError):
            ocr.parse_profile_numeric(settings, name, invalid)


def test_persist_mirrors_profile_wizard_v3_and_invalidates_validation(monkeypatch):
    app = SimpleNamespace(
        settings=AppSettings(), project=SimpleNamespace(root=Path("/tmp/test-dictionary")),
        _batch_active=False, status_var=SimpleNamespace(set=lambda s: None),
    )
    app.settings.profile_last_validated_pages = [1, 2]
    called = []
    app.save_settings = lambda: called.append("save")
    app.sync_quick_settings = lambda: called.append("sync")
    app.redraw = lambda: called.append("redraw")
    monkeypatch.setattr(
        persistence, "write_project_profile",
        lambda path, settings, key, force: called.append(("profile", path, key, force)),
    )
    persistence.persist_profile_changes(app)
    assert app.settings.profile_last_validated_pages == []
    assert [called[0], called[-2], called[-1]] == ["save", "sync", "redraw"]
    assert called[1][0] == "profile" and called[1][-1] is True
    app._batch_active = True
    assert persistence.profile_changes_allowed(app) is False


def test_profile_preset_uses_existing_backend_and_symbol_roles():
    src = Path(ocr.__file__).read_text(encoding="utf-8")
    for snippet in (
        "apply_headword_profile(settings, name)",
        "recommended_headword_structures(name)",
        "profile_tail_structure_defaults(name)",
        "profile_symbol_inventory_defaults(name)",
        "_normalize_cjk_visual_symbol_roles(",
        "settings.profile_parser_controls_version = 1",
        "settings.profile_tail_structure_version = 1",
        "settings.profile_symbol_inventory_version = 1",
        "settings.paddle_allow_strong_edge_visual_rescue = value",
    ):
        assert snippet in src


def test_legacy_profile_alias_uses_same_selection_as_wizard():
    from picture_capture.profile.semantics import ordered_headword_profiles
    choices = ordered_headword_profiles()
    for label, key in choices:
        assert ocr.profile_label_for_current(key, choices) == label
    # The Profile preset resolver maps unknown historic IDs to its custom preset.
    assert ocr.profile_label_for_current("not-a-real-preset", choices) == next(
        label for label, key in choices if key == "custom"
    )
    source = Path(ocr.__file__).read_text(encoding="utf-8")
    assert 'if name == "cjk_visual":' in source
    assert "serialize_visual_marker_samples(samples)" in source
    assert 'settings.paddle_allow_strong_edge_visual_rescue = bool(' in source


def test_profile_specificity_zero_and_large_column_round_trip():
    from picture_capture.models import AppSettings
    from picture_capture.ui import compact_headword_profile_menu as ocr

    settings = AppSettings(column_width=80001, paddle_left_tolerance=0)
    assert ocr.read_profile_numeric(settings, "paddle_left_tolerance") == 0.0
    assert ocr.parse_profile_numeric(settings, "paddle_left_tolerance", "0") == 0
    for pixels in (1, 123, 54321):
        settings.paddle_left_tolerance = pixels
        shown = ocr.read_profile_numeric(settings, "paddle_left_tolerance")
        assert ocr.parse_profile_numeric(settings, "paddle_left_tolerance", str(shown)) == pixels


def test_native_deferred_headword_panel_uses_live_settings_and_real_chooser(monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from picture_capture.ui.deferred_workspace_panel import DeferredWorkspacePanel
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    try:
        content = ttk.Frame(root)
        content.pack(fill="both", expand=True)
        old = ttk.Frame(content)
        old.pack(fill="x")
        title = "三之一、OCR画线设置"
        app = SimpleNamespace(settings=AppSettings(column_width=600, paddle_left_tolerance=30),
                              current_page=None, project=None, workspace_tools_active="old",
                              workspace_tools_content=content, workspace_tools_heading=tk.StringVar(),
                              workspace_tools_canvas=tk.Canvas(root), status_var=tk.StringVar(),
                              workspace_tools_scrollbar_refresh=lambda: None)
        build_calls = []
        def build(parent):
            build_calls.append(app.settings)
            return ocr.build_headword_profile_menu(app, parent)
        host = DeferredWorkspacePanel(content, build=build, prepare=lambda panel: None)
        app.workspace_tools_sections = {"old": old, title: host}
        host.refresh_from_settings()
        assert not build_calls and not host.winfo_children()
        app.settings = AppSettings(column_width=400, paddle_left_tolerance=36,
                                   dictionary_profile_id="custom", dictionary_custom_profile_name="甲辞典")
        assert workspace_tools.choose_workspace_section(app, title)
        assert build_calls == [app.settings] and host.winfo_manager() == "pack"
        assert old.winfo_manager() == "" and app.workspace_tools_active == title
        panel = host.ensure_ready()
        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)
        entries = [w for w in widgets(panel) if isinstance(w, ttk.Entry)]
        assert "9" in [w.get() for w in entries]
        combo = next(w for w in widgets(panel) if isinstance(w, ttk.Combobox))
        assert "甲辞典" in combo.get()
        app.settings = AppSettings(column_width=500, paddle_left_tolerance=55,
                                   dictionary_profile_id="custom", dictionary_custom_profile_name="乙辞典")
        assert workspace_tools.choose_workspace_section(app, "old")
        assert workspace_tools.choose_workspace_section(app, title)
        assert "11" in [w.get() for w in entries]
        assert "乙辞典" in combo.get() and not any("甲辞典" in v for v in combo.cget("values"))
        assert len(build_calls) == 1

        def fail(parent):
            ttk.Frame(parent)
            raise ValueError("test first-use failure")
        failed = DeferredWorkspacePanel(content, build=fail, prepare=lambda p: None)
        app.workspace_tools_sections["failed"] = failed
        assert not workspace_tools.choose_workspace_section(app, "failed")
        assert app.workspace_tools_active == title and host.winfo_manager() == "pack"
        assert not failed.winfo_children() and "test first-use failure" in app.status_var.get()
    finally:
        root.destroy()
