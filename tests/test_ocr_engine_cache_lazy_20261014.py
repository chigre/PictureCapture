"""Optional Tesseract raw cache and conservative deferred diagnostics."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from picture_capture.models import AppSettings
from picture_capture.ocr.lazy_secondary import can_skip_tesseract_diagnostic_column
from picture_capture.ocr.tesseract_raw_cache import TesseractRawCache, tesseract_variant_path
from picture_capture.ui.settings import schema


def _cache(path, signature="image-v1", *, force=False, language="spa", status=None):
    return TesseractRawCache(
        path, signature,
        language=language, executable="/usr/bin/tesseract",
        auto_psm=True, fixed_psm=6, vertical=False,
        engine_status=status or {"version": "5.4"},
        force_refresh=force,
    )


def test_per_psm_raw_cache_roundtrip_and_parser_only_reuse(tmp_path):
    source = tmp_path / "00001.json"
    first = _cache(source)
    sample = [{"text": "hola v.", "confidence": 0.93, "box": [2, 8, 42, 28]}]
    assert first.read(0, 4) is None
    first.record(0, 4, sample, "hola v.")
    first.record(0, 6, [], "")
    first.save()
    assert tesseract_variant_path(source).is_file()
    second = _cache(source)
    assert second.read(0, 4) == (sample, "hola v.")
    assert second.read(0, 6) == ([], "")
    assert second.read(1, 4) is None


def test_tesseract_cache_key_rejects_image_language_version_and_force_change(tmp_path):
    source = tmp_path / "00001.json"
    original = _cache(source)
    original.record(
        0, 6,
        [{"text": "test", "confidence": 0.95, "box": [1, 2, 3, 4]}],
        "test",
    )
    original.save()
    assert _cache(source, "image-v2").read(0, 6) is None
    assert _cache(source, language="fra").read(0, 6) is None
    assert _cache(source, status={"version": "6.0"}).read(0, 6) is None
    assert _cache(source, force=True).read(0, 6) is None


def test_bad_tesseract_raw_records_fail_closed(tmp_path):
    source = tmp_path / "00001.json"
    initial = _cache(source)
    initial.record(0, 4, [{"text": "no", "confidence": 0.3, "box": ["a", 0, 1, 4]}], "")
    initial.save()
    assert _cache(source).read(0, 4) is None
    tesseract_variant_path(source).write_text("invalid JSON", encoding="utf-8")
    assert _cache(source).read(0, 4) is None


def _row(text, *, confidence=0.97, selected=True):
    return {
        "text": text, "accepted": selected, "confidence": confidence,
        "features": {"structural_cue": True, "at_left": True},
        "pos_cue": "v.",
    }


def _lazy(rows, **overrides):
    options = {
        "enabled": True, "paddle_enabled": True,
        "tesseract_enabled": True, "rescue_enabled": False,
        "arbitration_enabled": False, "lens_mode": "off",
    }
    options.update(overrides)
    return can_skip_tesseract_diagnostic_column(rows, **options)


def test_lazy_secondary_only_skips_high_trust_diagnostic_columns():
    valid = [_row("alpha"), _row("beta")]
    assert _lazy(valid)
    assert not _lazy(valid, enabled=False)
    assert not _lazy(valid, rescue_enabled=True)
    assert not _lazy(valid, arbitration_enabled=True)
    assert not _lazy(valid, lens_mode="conflict")
    assert not _lazy(valid, paddle_enabled=False)
    assert not _lazy(valid, tesseract_enabled=False)
    assert not _lazy(valid[:1])
    assert not _lazy(valid + [_row("suspect", selected=False)])
    assert not _lazy(valid + [_row("faint", confidence=0.60)])


def test_ocr_performance_toggles_default_off_and_project_persisted(tmp_path):
    default = AppSettings()
    assert default.ocr_cache_tesseract_raw is False
    assert default.ocr_lazy_tesseract_diagnostics is False
    checks = dict((key, name) for name, key in schema.OCR_ADVANCED_CHECKS)
    assert "ocr_cache_tesseract_raw" in checks
    assert "ocr_lazy_tesseract_diagnostics" in checks
    for key in ("ocr_cache_tesseract_raw", "ocr_lazy_tesseract_diagnostics"):
        assert "默认关闭" in schema.CHECK_HELP[key]
    project = tmp_path / "settings.json"
    AppSettings(
        ocr_cache_tesseract_raw=True,
        ocr_lazy_tesseract_diagnostics=True,
    ).to_json(project)
    reloaded = AppSettings.from_json(project)
    assert reloaded.ocr_cache_tesseract_raw and reloaded.ocr_lazy_tesseract_diagnostics


def test_performance_controls_are_not_misplaced_in_profile_checks():
    from picture_capture.ui.settings import schema

    keys = {
        "ocr_resume_completed_pages",
        "ocr_cache_tesseract_raw",
        "ocr_lazy_tesseract_diagnostics",
    }
    advanced = {name for _title, name in schema.OCR_ADVANCED_CHECKS}
    profile = {name for _title, name in schema.PROFILE_CHECKS}
    assert keys <= advanced
    assert keys.isdisjoint(profile)
    assert all(key in schema.CHECK_HELP for key in keys)

def test_identical_tesseract_cache_skips_atomic_publication(tmp_path, monkeypatch):
    from picture_capture.ocr import tesseract_raw_cache as owner

    source = tmp_path / "00001.json"
    cache = _cache(source)
    sample = [{"text": "中文 café", "confidence": 0.93, "box": [2, 8, 42, 28]}]
    cache.record(0, 4, sample, "中文 café")
    cache.save()
    path = cache.path
    previous = path.read_bytes()
    stamp = path.stat().st_mtime_ns
    real_writer = owner.write_text_atomic
    writes = []

    def observed(path, text):
        writes.append(path)
        real_writer(path, text)

    monkeypatch.setattr(owner, "write_text_atomic", observed)
    reloaded = _cache(source)
    assert reloaded.read(0, 4) == (sample, "中文 café")
    reloaded.save()
    assert writes == []
    assert path.stat().st_mtime_ns == stamp
    assert path.read_bytes() == previous

    path.write_bytes(b"invalid JSON")
    reloaded.save()
    assert writes == [path]
    assert path.read_bytes() == previous

    reloaded.record(0, 6, [], "")
    reloaded.save()
    assert writes == [path, path]
    assert _cache(source).read(0, 6) == ([], "")


def test_tesseract_cache_replaces_symlink_even_with_identical_bytes(tmp_path):
    cache = _cache(tmp_path / "00001.json")
    cache.save()
    previous = cache.path.read_bytes()
    foreign = tmp_path / "foreign.json"
    foreign.write_bytes(previous)
    cache.path.unlink()
    try:
        cache.path.symlink_to(foreign)
    except (OSError, NotImplementedError):
        pytest.skip("symlink unavailable")
    cache.save()
    assert not cache.path.is_symlink()
    assert cache.path.read_bytes() == foreign.read_bytes() == previous


def test_tesseract_cache_comparison_failure_retains_writer_attempt(tmp_path, monkeypatch):
    from picture_capture.ocr import tesseract_raw_cache as owner

    cache = _cache(tmp_path / "00001.json")
    cache.save()
    old = cache.path.read_bytes()
    real_writer = owner.write_text_atomic
    calls = []

    def unavailable(*args):
        raise PermissionError("synthetic comparison failure")

    def writer(path, text):
        calls.append(path)
        real_writer(path, text)

    monkeypatch.setattr(owner, "_file_bytes_equal", unavailable)
    monkeypatch.setattr(owner, "write_text_atomic", writer)
    cache.save()
    assert calls == [cache.path]
    assert cache.path.read_bytes() == old

@pytest.mark.parametrize("vertical,auto_psm,fixed_psm,expected", [
    (False, True, 4, (4, 6)),
    (False, True, 11, (4, 6)),
    (False, False, 6, (6,)),
    (False, False, 0, (3,)),
    (True, True, 6, (5,)),
    (True, False, 11, (5,)),
])
def test_effective_page_psm_policy(vertical, auto_psm, fixed_psm, expected):
    from picture_capture.ocr.channel_policy import page_tesseract_psms
    assert page_tesseract_psms(vertical=vertical, auto_psm=auto_psm,
                              fixed_psm=fixed_psm) == expected


def test_real_cache_reuses_only_equivalent_page_psm_settings(tmp_path):
    source = tmp_path / "00001.json"
    options = dict(language="eng", executable="tesseract", auto_psm=True,
                   fixed_psm=6, vertical=False, engine_status={"version": "5"},
                   line_merge_y_ratio=0.7)

    def cache(**changes):
        return TesseractRawCache(source, "pixels-v1", **dict(options, **changes))

    sample = [{"text": "lemma", "confidence": 0.95, "box": [1, 2, 10, 8]}]
    first = cache()
    first.record(0, 4, sample, "lemma")
    first.record(0, 6, [], "")
    first.save()
    reopened = cache(fixed_psm=11)
    assert reopened.read(0, 4) == (sample, "lemma")
    assert reopened.read(0, 6) == ([], "")
    assert cache(auto_psm=False).read(0, 6) is None
    assert cache(line_merge_y_ratio=0.9).read(0, 4) is None
    assert cache(force_refresh=True).read(0, 4) is None
    assert cache(vertical=True).read(0, 4) is None

    vertical = cache(vertical=True)
    vertical.record(0, 5, sample, "lemma")
    vertical.save()
    assert cache(vertical=True, auto_psm=False, fixed_psm=11).read(0, 5) == (
        sample, "lemma")
    assert cache(vertical=True, line_merge_y_ratio=0.9).read(0, 5) is None


def test_previous_raw_cache_key_is_safe_miss(tmp_path):
    import hashlib
    from picture_capture.ocr.tesseract_raw_cache import CACHE_FORMAT

    source = tmp_path / "old.json"
    status = {"version": "5"}
    old_params = dict(format=CACHE_FORMAT, ocr_input_signature="pixels-v1",
                      language="eng", executable="tesseract", auto_psm=True,
                      fixed_psm=6, vertical=False, engine_status=status)
    old_key = hashlib.sha256(json.dumps(
        old_params, sort_keys=True, default=str, ensure_ascii=False,
    ).encode("utf-8")).hexdigest()
    path = tesseract_variant_path(source)
    path.write_text(json.dumps(dict(format=CACHE_FORMAT, key=old_key,
                                    records={"0:4": {"records": [], "text": ""}})),
                    encoding="utf-8")
    old_bytes = path.read_bytes()
    reopened = TesseractRawCache(source, "pixels-v1", language="eng",
                                executable="tesseract", auto_psm=True, fixed_psm=6,
                                vertical=False, engine_status=status,
                                line_merge_y_ratio=0.7)
    assert reopened.read(0, 4) is None
    assert path.read_bytes() == old_bytes
    reopened.record(0, 4, [], "")
    reopened.save()
    assert TesseractRawCache(source, "pixels-v1", language="eng",
                            executable="tesseract", auto_psm=True, fixed_psm=4,
                            vertical=False, engine_status=status,
                            line_merge_y_ratio=0.7).read(0, 4) == ([], "")

def test_exact_band_cache_partial_reuse_and_transform_invalidation(tmp_path):
    from PIL import Image
    from picture_capture.ocr.tesseract_raw_cache import (
        PAGE_BAND_SOURCE, source_band_signature,
    )

    source = tmp_path / "page.json"
    options = dict(language="eng", executable="tesseract", auto_psm=True,
                   fixed_psm=6, vertical=False, engine_status={"version": "5"},
                   line_merge_y_ratio=0.7)

    def cache(**overrides):
        return TesseractRawCache(source, PAGE_BAND_SOURCE, **dict(options, **overrides))

    sample = [{"text": "lemma", "confidence": 0.95, "box": [1, 2, 10, 8]}]
    with Image.new("RGB", (30, 40), "white") as left, Image.new("RGB", (30, 40), "gray") as right:
        a = source_band_signature(left, "identity")
        b = source_band_signature(right, "identity")
        assert a != b
        with left.copy() as same:
            assert source_band_signature(same, "identity") == a
        first = cache()
        first.record(0, 4, sample, "lemma", band_signature=a)
        first.record(1, 4, sample, "lemma", band_signature=b)
        first.record(0, 6, [], "")  # cannot publish without verified input
        first.save()
        left.putpixel((10, 10), (0, 0, 0))
        changed = source_band_signature(left, "identity")
        assert changed != a
        reopened = cache(fixed_psm=11)
        assert reopened.read(0, 4, band_signature=changed) is None
        assert reopened.read(1, 4, band_signature=b) == (sample, "lemma")
        assert reopened.read(1, 4) is None
        assert reopened.read(0, 6, band_signature=a) is None
        assert reopened.read(1, 4, band_signature=source_band_signature(right, "mirror_x")) is None
        with Image.new("RGB", (40, 30), "gray") as different_size:
            assert source_band_signature(different_size, "identity") != b
        assert cache(force_refresh=True).read(1, 4, band_signature=b) is None
        assert cache(language="fra").read(1, 4, band_signature=b) is None
        assert cache(line_merge_y_ratio=0.9).read(1, 4, band_signature=b) is None

        reopened.record(0, 4, [], "", band_signature=changed)
        reopened.save()
        again = cache()
        assert again.read(0, 4, band_signature=changed) == ([], "")
        assert again.read(0, 4, band_signature=a) is None
        assert again.read(1, 4, band_signature=b) == (sample, "lemma")


def test_page_band_cache_does_not_adopt_old_page_signature(tmp_path):
    from picture_capture.ocr.tesseract_raw_cache import PAGE_BAND_SOURCE

    source = tmp_path / "page.json"
    options = dict(language="eng", executable="tesseract", auto_psm=True,
                   fixed_psm=6, vertical=False, engine_status={"version": "5"})
    old = TesseractRawCache(source, "old-paddle-signature", **options)
    old.record(0, 4, [], "")
    old.save()
    before = old.path.read_bytes()
    new = TesseractRawCache(source, PAGE_BAND_SOURCE, **options)
    assert new.read(0, 4, band_signature="verified") is None
    assert new.path.read_bytes() == before
