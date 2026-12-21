"""Phase 22: sensitivity witnesses for conditional OCR parameter consumers."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture import ocr_channel, paddle_headwords_core as core
from picture_capture.models import AppSettings
from picture_capture.ocr import boundary_measurements, visual_rescue_policy
from picture_capture.profile.ocr_parameter_contract import validate_reviewed_input


def test_column_band_ratio_and_explicit_width():
    transform = SimpleNamespace(kind="identity", canonical_size=lambda size: size)
    geo = SimpleNamespace(transform=transform, top=0, bottom=8,
                          column_starts=[5], column_widths=[100],
                          x_at=lambda column, y: 5)
    source = np.tile(np.arange(120, dtype=np.uint8)[None, :, None], (8, 1, 3))
    settings = AppSettings(column_width=100, paddle_band_left_margin=2,
                           paddle_band_width_ratio=100.0)
    with Image.fromarray(source, "RGB") as image:
        def capture(s, width=None):
            band, top, left = core.unwrap_column_band(
                image, geo, 0, s, source_width=width, source_rgb=source)
            try:
                return band.size, band.tobytes(), top, left
            finally:
                band.close()

        full = capture(settings)
        half = capture(replace(settings, paddle_band_width_ratio=50.0))
        assert full[0] == (102, 8)
        assert half[0] == (52, 8)
        assert full[2:] == half[2:] == (0, 2)
        assert capture(settings, 80) == capture(
            replace(settings, paddle_band_width_ratio=50.0), 80)
        assert capture(replace(settings, paddle_band_width_ratio=1.0)) == capture(
            replace(settings, paddle_band_width_ratio=2.0))
        assert capture(replace(settings, paddle_band_left_margin=5))[0] == (105, 8)


@pytest.mark.parametrize("value", [0, 101, float("nan"), float("inf")])
def test_new_band_width_input_rejects_outside_effective_range(value):
    with pytest.raises(ValueError):
        validate_reviewed_input("paddle_band_width_ratio", value)


def test_header_rule_parameters_and_disabled_gate():
    gray = np.full((50, 20), 255, dtype=np.uint8)
    gray[10, :12] = 0
    settings = AppSettings(paddle_auto_header_rule=True,
                           paddle_header_search_height=20,
                           paddle_header_rule_ink_ratio=0.55,
                           paddle_header_rule_margin=0)
    cutoff = lambda s: boundary_measurements.header_cutoff(gray, s, 1.0)
    base = cutoff(settings)
    assert base > 0
    assert cutoff(replace(settings, paddle_header_rule_margin=5)) == base + 5
    assert cutoff(replace(settings, paddle_header_rule_ink_ratio=0.7)) == 0
    assert cutoff(replace(settings, paddle_header_search_height=5)) == 0
    assert cutoff(replace(settings, paddle_auto_header_rule=False,
                          paddle_header_rule_margin=20,
                          paddle_header_rule_ink_ratio=0.1)) == 0


def test_visual_rescue_legacy_and_explicit_thresholds():
    settings = AppSettings(profile_tail_structure_version=0,
                           paddle_allow_strong_edge_visual_rescue=True,
                           paddle_boldness_ratio=1.1,
                           paddle_rec_score_threshold=0.2,
                           paddle_strong_edge_visual_boldness_ratio=1.8,
                           paddle_strong_edge_visual_height_ratio=1.2,
                           paddle_strong_edge_visual_min_confidence=0.8)
    resolve = visual_rescue_policy.ordinary_visual_rescue_thresholds
    rescue = visual_rescue_policy.ordinary_strong_edge_visual_rescue
    evidence = dict(at_left=True, below_header=True, boldness_ratio=1.3,
                    height_ratio=1.0, confidence=0.6,
                    looks_like_continuation=False, marker_noise=False,
                    thresholds_fn=resolve)
    parsed = SimpleNamespace(normalized="lemma")
    assert resolve(settings)["source"] == "legacy_hidden_thresholds"
    assert not rescue(settings, parsed, **evidence)
    relaxed = replace(settings, paddle_strong_edge_visual_boldness_ratio=1.2,
                      paddle_strong_edge_visual_height_ratio=0.9,
                      paddle_strong_edge_visual_min_confidence=0.5)
    assert rescue(relaxed, parsed, **evidence)
    explicit = replace(settings, profile_tail_structure_version=1,
                       profile_tail_allow_visual_rescue=True)
    assert resolve(explicit)["source"] == "visible_profile_specificity"
    assert rescue(explicit, parsed, **evidence)
    assert resolve(explicit) == resolve(replace(
        explicit, paddle_strong_edge_visual_boldness_ratio=9.0,
        paddle_strong_edge_visual_height_ratio=9.0,
        paddle_strong_edge_visual_min_confidence=1.0,
        paddle_allow_strong_edge_visual_rescue=False))
    assert not rescue(replace(explicit, paddle_boldness_ratio=1.4), parsed, **evidence)
    assert not rescue(replace(explicit, paddle_rec_score_threshold=0.7), parsed, **evidence)
    assert not rescue(replace(explicit, profile_tail_allow_visual_rescue=False), parsed, **evidence)


def test_engine_plan_overlapping_switches():
    settings = AppSettings(paddle_use_paddleocr=True,
                           paddle_compare_tesseract=False,
                           paddle_tesseract_rescue=False,
                           paddle_enable_lens=False,
                           paddle_lens_mode="off")
    plan = ocr_channel.resolve_ocr_channel_plan
    assert plan(settings).enabled_engines == ("paddle",)
    compare = replace(settings, paddle_compare_tesseract=True)
    rescue = replace(settings, paddle_tesseract_rescue=True)
    assert plan(compare) == plan(rescue) == plan(replace(compare, paddle_tesseract_rescue=True))
    assert plan(compare).enabled_engines == ("paddle", "tesseract")
    assert plan(replace(settings, paddle_enable_lens=True)) == plan(settings)
    assert plan(replace(settings, paddle_lens_mode="full")) == plan(settings)
    diagnostic = plan(replace(settings, paddle_enable_lens=True, paddle_lens_mode="diagnostic"))
    assert diagnostic.enabled_engines == ("paddle", "lens")
    assert diagnostic.voting_engines == ("paddle",)
    fallback = plan(replace(settings, paddle_use_paddleocr=False, ocr_engine="google_lens"))
    assert fallback.enabled_engines == fallback.voting_engines == ("lens",)
    assert fallback.lens_mode == "full"
