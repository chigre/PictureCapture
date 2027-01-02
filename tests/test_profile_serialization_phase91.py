"""Preparation and canonical writer bytes agree, without schema changes."""
from dataclasses import asdict
import json
from pathlib import Path

import pytest

from picture_capture import models
from picture_capture.models import AppSettings
from picture_capture.profile.dictionary import serialize_project_profile, write_project_profile
from picture_capture.profile.settings_storage_io import serialize_settings_json
from picture_capture.io.formats import native_text_bytes


def _deps():
    return dict(canonicalize_app_settings_payload=models.canonicalize_app_settings_payload,
                _normalize_display_opacity=models._normalize_display_opacity,
                asdict=asdict, json=json)


@pytest.mark.parametrize("profile", ["latin_structured_symbols", "custom", "cjk_visual"])
def test_canonical_preparation_matches_real_writers(tmp_path, profile):
    settings = AppSettings(dictionary_profile_id=profile, ocr_language="eng",
                           columns=2, guide_opacity=57.0,
                           dictionary_full_name="词典 café 𠯩")
    original = asdict(settings)
    settings_text = serialize_settings_json(settings, deps=_deps())
    profile_text = serialize_project_profile(settings, profile)
    assert list(tmp_path.iterdir()) == [] and asdict(settings) == original
    target, sidecar = tmp_path / "settings.json", tmp_path / "dictionary_profile.json"
    settings.to_json(target)
    write_project_profile(sidecar, settings, profile, force=True)
    assert target.read_bytes() == native_text_bytes(settings_text)
    assert sidecar.read_bytes() == native_text_bytes(profile_text)
    restored = AppSettings.from_json(target)
    assert restored.columns == 2 and restored.dictionary_full_name == original["dictionary_full_name"]
    assert json.loads(profile_text)["schema_version"] == 3


def test_legacy_profile_remains_unchanged_without_explicit_force(tmp_path):
    path = tmp_path / "dictionary_profile.json"
    legacy = b'{"format":"picture-capture-dictionary-profile-v2","preset":"custom"}'
    path.write_bytes(legacy)
    settings = AppSettings()
    serialize_project_profile(settings)
    write_project_profile(path, settings)
    assert path.read_bytes() == legacy


def test_failed_preparation_cannot_modify_existing_files(tmp_path):
    target, sidecar = tmp_path / "settings.json", tmp_path / "dictionary_profile.json"
    target.write_bytes(b"previous settings")
    sidecar.write_bytes(b"previous profile")
    settings = AppSettings()
    def fail(_payload):
        raise ValueError("injected canonicalization error")
    with pytest.raises(ValueError, match="injected"):
        serialize_settings_json(settings, deps=dict(_deps(), canonicalize_app_settings_payload=fail))
    settings.columns = "invalid"
    with pytest.raises(ValueError):
        serialize_project_profile(settings)
    assert target.read_bytes() == b"previous settings" and sidecar.read_bytes() == b"previous profile"
