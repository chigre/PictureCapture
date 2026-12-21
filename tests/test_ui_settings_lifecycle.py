from __future__ import annotations

import ast
from pathlib import Path

from picture_capture.ui.settings import lifecycle as settings_lifecycle


ROOT = Path(__file__).resolve().parents[1]


def test_settings_lifecycle_module_has_no_reverse_app_dependency() -> None:
    source = Path(settings_lifecycle.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "picture_capture.app" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "picture_capture.app"}


def test_settings_lifecycle_extraction_keeps_dialog_wrappers_and_save_boundary() -> None:
    app = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    helper = (
        ROOT / "src" / "picture_capture" / "ui" / "settings" / "lifecycle.py"
    ).read_text(encoding="utf-8")

    settings_start = app.index("class SettingsDialog")
    settings_end = app.index("class ReviewWindow", settings_start)
    settings = app[settings_start:settings_end]

    for method, helper_name in (
        ("_schedule_autosave", "schedule_autosave"),
        ("_run_autosave", "run_autosave"),
        ("_validate_settings_now", "validate_settings_now"),
        ("_close_validated", "close_validated"),
    ):
        assert f"def {method}(" in settings
        assert f"_settings_lifecycle_ui.{helper_name}(" in settings

    assert "def save(" in settings
    assert "dialog.save(close=close, show_errors=show_errors)" in helper
    assert "_save_without_partial_settings(dialog, close=False, show_errors=False)" in helper
    assert "_save_without_partial_settings(dialog, close=False, show_errors=True)" in helper
    assert "_save_without_partial_settings(dialog, close=True, show_errors=False)" in helper
    assert "dialog.after(450, dialog._run_autosave)" in helper



def test_invalid_filter_rules_do_not_publish_integrated_crop_settings(monkeypatch):
    from dataclasses import asdict
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings

    settings = AppSettings()
    before = asdict(settings)
    writes = []
    def reject_rules(*_args):
        raise ValueError("invalid test filter rule")
    monkeypatch.setattr(gui, "parse_headword_filter_rules", reject_rules)
    parent = SimpleNamespace(settings=settings, image=None, project=None)
    dialog = SimpleNamespace(
        parent=parent, vars={"columns": SimpleNamespace(get=lambda: "3")},
        SETTING_CHOICES={}, _casts={"columns": int},
        _current_profile_key=lambda: settings.dictionary_profile_id,
        rules_text=SimpleNamespace(get=lambda *_args: "bad"),
        _save_integrated_crop_settings=lambda: writes.append("crop"),
    )
    dialog.save = lambda **kwargs: gui.SettingsDialog.save(dialog, **kwargs)
    assert not settings_lifecycle._save_without_partial_settings(
        dialog, close=False, show_errors=False,
    )
    assert dialog._last_settings_error == "invalid test filter rule"
    assert not writes
    assert asdict(settings) == before


def test_unchanged_modeless_geometry_preserves_newer_project_values():
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings

    settings = AppSettings(
        start_y=123, column_width=2345, profile_header_mode="present",
        profile_header_percent=6.123456,
    )
    parent = SimpleNamespace(
        settings=settings, image=SimpleNamespace(width=30000, height=20000),
        project=None, sync_quick_settings=lambda: None, redraw=lambda: None,
    )
    inputs = {"start_y": "6.12", "column_width": "7.82"}
    values = dict(inputs)
    dialog = SimpleNamespace(
        parent=parent, vars={key: SimpleNamespace(get=lambda k=key: values[k])
                             for key in values},
        SETTING_CHOICES={}, SETTING_LABELS={}, _casts={key: float for key in values},
        _geometry_saved_inputs=dict(inputs),
        _current_profile_key=lambda: settings.dictionary_profile_id,
        rules_text=SimpleNamespace(get=lambda *_: ""),
        _save_integrated_crop_settings=lambda: None,
    )
    # External edit after the modeless dialog was opened.
    settings.column_width = 2347
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert settings.column_width == 2347
    assert settings.start_y == 123
    assert settings.profile_header_percent == 6.123456

    values["start_y"] = "7.5"
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert settings.start_y == 1500
    assert settings.profile_header_percent == 7.5
    assert dialog._geometry_saved_inputs["start_y"] == "7.5"
    # After a successful save the new input is the unchanged baseline.
    settings.profile_header_percent = 7.54321
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert settings.profile_header_percent == 7.54321


def test_unchanged_non_geometry_inputs_preserve_external_edits():
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings

    settings = AppSettings(guide_opacity=60.0, show_column_guides=True)
    values = {"guide_opacity": "60.0", "show_column_guides": True, "right_ratio": "100"}
    dialog = SimpleNamespace(
        parent=SimpleNamespace(settings=settings, image=None, project=None,
                               sync_quick_settings=lambda: None, redraw=lambda: None),
        vars={name: SimpleNamespace(get=lambda n=name: values[n]) for name in values},
        SETTING_CHOICES={}, SETTING_LABELS={}, _casts={"guide_opacity": float, "right_ratio": float},
        _settings_saved_inputs={name: str(value) for name, value in values.items()},
        _crop_saved_inputs={}, crop_vars={},
        _current_profile_key=lambda: (_ for _ in ()).throw(AssertionError("unchanged Profile")),
        _save_integrated_crop_settings=lambda: (_ for _ in ()).throw(AssertionError("unchanged crop")),
        rules_text=SimpleNamespace(get=lambda *_: ""),
    )
    settings.guide_opacity = 45.5
    settings.show_column_guides = False
    values["right_ratio"] = "90"
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert settings.guide_opacity == 45.5
    assert settings.show_column_guides is False
    assert settings.right_ratio == 90
    values["guide_opacity"] = "33.5"
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert settings.guide_opacity == 33.5
    settings.right_ratio = 85
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert settings.right_ratio == 85


def test_clean_settings_form_skips_repeated_publication_and_redraw():
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings

    calls = []
    settings = AppSettings()
    dialog = SimpleNamespace(
        parent=SimpleNamespace(settings=settings, image=None, project=None,
                               sync_quick_settings=lambda: calls.append("sync"),
                               redraw=lambda: calls.append("redraw")),
        vars={}, SETTING_CHOICES={}, SETTING_LABELS={}, _casts={},
        _settings_saved_inputs={}, _crop_saved_inputs={}, crop_vars={},
        rules_text=SimpleNamespace(get=lambda *_: ""),
        _save_integrated_crop_settings=lambda: calls.append("crop"),
        destroy=lambda: calls.append("close"),
    )
    # First save can normalize existing legacy defaults; after that the
    # unchanged dialog must not trigger a second synchronization/redraw.
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    calls.clear()
    assert gui.SettingsDialog.save(dialog, close=True, show_errors=False)
    assert calls == ["close"]


def test_center_language_change_respects_explicit_backend_edits():
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings
    from picture_capture.profile.dictionary import language_effective_settings

    settings = AppSettings(ocr_language="eng", paddle_language="en")
    values = {"ocr_language": "eng", "paddle_language": "en", "layout_writing_mode": "horizontal-tb"}
    dialog = SimpleNamespace(
        parent=SimpleNamespace(settings=settings, image=None, project=None,
                               sync_quick_settings=lambda: None, redraw=lambda: None),
        vars={name: SimpleNamespace(get=lambda n=name: values[n]) for name in values},
        SETTING_CHOICES={}, SETTING_LABELS={}, _casts={name: str for name in values},
        _settings_saved_inputs=dict(values), _crop_saved_inputs={}, crop_vars={},
        rules_text=SimpleNamespace(get=lambda *_: ""),
    )
    values.update(ocr_language="jpn", paddle_language="custom_model")
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert settings.paddle_language == "custom_model"
    assert settings.paddle_lens_language == "jpn"
    assert settings.tesseract_language == language_effective_settings("jpn")["tesseract_language"]
    values["layout_writing_mode"] = "vertical-rl"
    assert gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    derived = language_effective_settings("jpn", "vertical-rl")
    assert settings.tesseract_language == derived["tesseract_language"]
    assert settings.paddle_language == derived["paddle_language"]


def test_reviewed_thresholds_reject_invalid_edits_and_preserve_unrelated_legacy_values():
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings
    from picture_capture.ui.settings import lifecycle

    settings = AppSettings(white_threshold_high=600, white_threshold_low=700)
    values = {"white_threshold_high": "600", "white_threshold_low": "700",
              "paddle_rec_score_threshold": "0.2", "right_ratio": "100"}
    dialog = SimpleNamespace(
        parent=SimpleNamespace(settings=settings, image=None, project=None,
                               sync_quick_settings=lambda: None, redraw=lambda: None),
        vars={name: SimpleNamespace(get=lambda n=name: values[n]) for name in values},
        SETTING_CHOICES={}, SETTING_LABELS={}, _casts={
            "white_threshold_high": int, "white_threshold_low": int,
            "paddle_rec_score_threshold": float, "right_ratio": float},
        _settings_saved_inputs=dict(values), _crop_saved_inputs={}, crop_vars={},
        rules_text=SimpleNamespace(get=lambda *_: ""),
    )
    dialog.save = lambda **kwargs: gui.SettingsDialog.save(dialog, **kwargs)
    save = lambda: lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    values["right_ratio"] = "90"
    assert save()
    assert settings.white_threshold_high == 600
    values["white_threshold_high"] = "650"
    assert not save()
    assert settings.white_threshold_high == 600
    values["white_threshold_high"] = "900"
    values["paddle_rec_score_threshold"] = "1.1"
    assert not save()
    assert settings.white_threshold_high == 600
    values["paddle_rec_score_threshold"] = "0.3"
    assert save()
    assert settings.white_threshold_high == 900
    assert settings.paddle_rec_score_threshold == 0.3


def test_stale_settings_dialog_cannot_publish_to_another_project():
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings
    settings = AppSettings()
    dialog = SimpleNamespace(
        parent=SimpleNamespace(settings=settings, project=object()),
        _settings_owner_project=object(),
    )
    assert not gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert "原项目" in dialog._last_settings_error


def test_settings_to_profile_handoff_never_discards_invalid_draft():
    from types import SimpleNamespace
    from picture_capture.models import AppSettings
    events = []
    settings = AppSettings()
    def rejected_save(**kwargs):
        events.append(kwargs)
        settings.columns = 9
        return False
    original_columns = settings.columns
    dialog = SimpleNamespace(parent=SimpleNamespace(settings=settings),
                             _autosave_job="pending", after_cancel=events.append,
                             save=rejected_save)
    assert not settings_lifecycle.close_for_profile(dialog)
    assert events == ["pending", {"close": True, "show_errors": True}]
    assert dialog._autosave_job is None
    assert settings.columns == original_columns
    dialog.save = lambda **kwargs: events.append(kwargs) or True
    assert settings_lifecycle.close_for_profile(dialog)


def test_ref_spinboxes_match_existing_validation_contract():
    from types import SimpleNamespace
    import pytest
    from picture_capture.ui.settings.schema import SETTING_SPIN
    for key in ("ref_box_width_lines", "ref_box_height_lines", "ref_match_threshold",
                "ref_match_scale_tolerance_percent", "ref_box_font_size",
                "ref_text_label_gap", "ref_text_label_padding", "ref_box_fill_opacity",
                "ref_box_filled_opacity", "ref_text_label_background_opacity"):
        low, high, _step = SETTING_SPIN[key]
        for value in (low, high):
            settings_lifecycle.validate_ref_box_controls({key: SimpleNamespace(get=lambda: value)})
        for value in (low - 0.001, high + 0.001, float("nan")):
            with pytest.raises(ValueError):
                settings_lifecycle.validate_ref_box_controls({key: SimpleNamespace(get=lambda: value)})


def test_unchanged_legacy_values_do_not_block_an_unrelated_edit():
    from types import SimpleNamespace
    import pytest
    saved = {"ref_match_threshold": "0.5", "keyboard_scroll_units": "11",
             "physical_row_projection_width_percent": "5", "right_ratio": "80"}
    values = dict(saved, right_ratio="90")
    variables = {name: SimpleNamespace(get=lambda n=name: values[n]) for name in values}
    edited = settings_lifecycle.edited_control_variables(variables, saved)
    assert set(edited) == {"right_ratio"}
    settings_lifecycle.validate_ref_box_controls(edited)
    settings_lifecycle.validate_compound_and_keyboard_controls(edited)
    settings_lifecycle.validate_projection_width(edited)
    values["ref_match_threshold"] = "0.55"
    with pytest.raises(ValueError):
        settings_lifecycle.validate_ref_box_controls(
            settings_lifecycle.edited_control_variables(variables, saved))


def test_new_invalid_color_cannot_publish_any_other_setting(monkeypatch):
    from dataclasses import asdict
    from types import SimpleNamespace
    from picture_capture import app as gui
    from picture_capture.models import AppSettings
    settings = AppSettings()
    old = asdict(settings)
    values = {"columns": "3", "ref_box_text_color": "invalid"}
    dialog = SimpleNamespace(
        parent=SimpleNamespace(settings=settings, image=None, project=None),
        vars={key: SimpleNamespace(get=lambda k=key: values[k]) for key in values},
        _settings_saved_inputs={"columns": str(settings.columns), "ref_box_text_color": settings.ref_box_text_color},
        SETTING_CHOICES={}, _casts={"columns": int, "ref_box_text_color": str},
    )
    dialog.save = lambda **kwargs: gui.SettingsDialog.save(dialog, **kwargs)
    assert not settings_lifecycle._save_without_partial_settings(dialog, close=False, show_errors=False)
    assert asdict(settings) == old
