"""Cross-entry settings scope and direct save regression witnesses (#671)."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from picture_capture.models import AppSettings
from picture_capture.profile.ocr_parameter_contract import (
    OCR_BACKEND_FIELDS, profile_inputs_configured, profile_validation_changed,
    retained_backend_overrides, should_reseed_headword_preset,
)
from picture_capture.ui.settings.parameter_validation import validate_shared_edited_settings


@pytest.mark.parametrize("name,value", [
    ("right_ratio", 0), ("paddle_band_width_ratio", 101),
    ("paddle_separator_roi_width_ratio", 5), ("paddle_max_input_side", 255),
    ("paddle_preprocessing", "unknown"), ("crop_parallel_workers", 9),
])
def test_shared_validation_only_rejects_edited_invalid_fields(name, value):
    # A stand-in preserves raw historical values even if the model's public
    # setter has since acquired a normalization policy.
    settings = SimpleNamespace(**{name: value})
    validate_shared_edited_settings(settings, {"guide_opacity"})
    with pytest.raises(ValueError):
        validate_shared_edited_settings(settings, {name})


def test_explicit_parser_draft_retains_backend_and_expert_thresholds():
    old = AppSettings(profile_setup_version=0, profile_parser_controls_version=1,
                      dictionary_profile_id="latin_regular", ocr_language="eng",
                      paddle_language="custom", paddle_gap_ratio=1.23)
    new = replace(old, dictionary_full_name="new volume")
    assert profile_inputs_configured(old)
    assert not should_reseed_headword_preset(old, new, "latin_regular")
    assert retained_backend_overrides(old, new) == {
        name: getattr(old, name) for name in OCR_BACKEND_FIELDS}
    assert should_reseed_headword_preset(old, new, "latin_regular", explicit=True)
    assert should_reseed_headword_preset(old, replace(new, ocr_language="jpn"), "latin_regular")
    assert not retained_backend_overrides(old, replace(new, ocr_language="jpn"))
    assert not profile_inputs_configured(AppSettings())


def test_column_offset_edit_invalidates_representative_evidence():
    old = AppSettings(profile_last_validated_pages=["sample.png"], column_start_offsets=[0, 0])
    assert profile_validation_changed(old, replace(old, column_start_offsets=[0, 5]))
    assert not profile_validation_changed(old, replace(old, column_start_offsets=[0, 0]))


def test_direct_form_save_restores_earlier_edits_when_later_input_fails(tmp_path, monkeypatch):
    from picture_capture import app as gui
    settings = AppSettings(columns=2)
    path = tmp_path / "settings.json"
    before = settings.columns
    dialog = SimpleNamespace(
        parent=SimpleNamespace(settings=settings, image=None, project=SimpleNamespace(root=tmp_path)),
        vars={"columns": SimpleNamespace(get=lambda: "3"),
              "right_ratio": SimpleNamespace(get=lambda: "0")},
        SETTING_CHOICES={}, SETTING_LABELS={}, _casts={"columns": int, "right_ratio": float},
        _settings_saved_inputs={"columns": str(before), "right_ratio": str(settings.right_ratio)},
        _crop_saved_inputs={}, crop_vars={}, _rules_saved_text="",
        rules_text=SimpleNamespace(get=lambda *_: ""),
    )
    monkeypatch.setattr(gui, "settings_path", lambda root: path)
    assert not gui.SettingsDialog.save(dialog, close=False, show_errors=False)
    assert settings.columns == before and settings.right_ratio == 100
    assert not path.exists()
    assert dialog.vars["columns"].get() == "3"
    assert "横线显示长度" in dialog._last_settings_error
