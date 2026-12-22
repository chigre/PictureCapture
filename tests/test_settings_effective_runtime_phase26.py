"""Phase 26: cache identity and explicit-tail rejection ownership."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

from PIL import Image

from picture_capture import paddle_headwords_core as core
from picture_capture.models import AppSettings
from picture_capture.ocr.headword_models import OCRRecord


def test_core_cache_uses_resolved_device_and_column_starts(monkeypatch):
    settings = AppSettings(paddle_use_paddleocr=True)
    geometry = SimpleNamespace(transform=SimpleNamespace(kind="identity"),
                               column_paths=[], column_starts=[2],
                               column_widths=[30], top=0, bottom=30)
    calls = []
    def device():
        calls.append(True)
        return "cpu"
    monkeypatch.setattr(core, "resolve_paddle_device", device)
    with Image.new("RGB", (40, 30), "white") as image:
        original = core._cache_signature(image, geometry, settings)
        assert calls == [True]
        assert core._cache_signature(
            image, geometry, replace(settings, paddle_device="gpu")) == original
        moved = SimpleNamespace(**dict(vars(geometry), column_starts=[3]))
        assert core._cache_signature(image, moved, settings) != original
        monkeypatch.setattr(core, "resolve_paddle_device", lambda: "gpu")
        assert core._cache_signature(image, geometry, settings) != original

        def forbidden():
            raise AssertionError("disabled Paddle must not probe device")
        monkeypatch.setattr(core, "resolve_paddle_device", forbidden)
        disabled = replace(settings, paddle_use_paddleocr=False)
        without = core._cache_signature(image, geometry, disabled)
        assert without != original
        assert core._cache_signature(
            image, geometry, replace(disabled, paddle_device="cpu")) == without


def test_explicit_tail_rejection_and_arbitration_ignore_legacy_pos_gate(monkeypatch):
    # Fix the visual-evidence seam to isolate the acceptance score / rejection
    # precedence, while running the actual record filter and pair arbitration.
    monkeypatch.setattr(core, "_ordinary_strong_edge_visual_rescue",
                        lambda *args, **kwargs: True)
    settings = AppSettings(
        ocr_language="ita", profile_tail_structure_version=1,
        profile_tail_require_selected=False, profile_tail_allow_visual_rescue=True,
        paddle_auto_header_rule=False, paddle_left_tolerance=40,
        paddle_band_left_margin=12, paddle_rec_score_threshold=0.2,
        paddle_min_candidate_score=100.0, paddle_require_visual_cue=False,
    )
    profile = core.load_dictionary_profile(preset="latin_regular", language="ita")
    outcomes = []
    with Image.new("RGB", (160, 100), "white") as band:
        for legacy in (False, True):
            active = replace(settings, paddle_require_pos_or_symbol=legacy)
            _, diagnostics = core.filter_headword_records(
                [OCRRecord("annuale", 0.96, (2, 20, 60, 38))],
                band, 0, 0, active, profile=profile,
            )
            row = next(row for row in diagnostics if "meta" not in row)
            assert row["normalized_headword"] == "annuale"
            assert row["accepted"] is False
            assert not row["features"]["structural_cue"]
            assert row["reject_reason"] == "score_below_threshold"
            assert row["features"]["strong_visual_fallback"]
            # No independent boundary in this synthetic arbitration witness.
            row = deepcopy(row)
            row["image_boundary_match"] = {}
            row["features"]["image_boundary_supported"] = False
            pair = core._make_ocr_pair(row, deepcopy(row), "test")
            result = core._arbitrate_pair(pair, 0, 0, active)
            assert result["selected"] is False
            outcomes.append(result["decision_reason"])
        assert outcomes[0] == outcomes[1]

        legacy_settings = replace(settings, profile_tail_structure_version=0,
                                  paddle_require_pos_or_symbol=True)
        _, diagnostics = core.filter_headword_records(
            [OCRRecord("annuale", 0.96, (2, 20, 60, 38))],
            band, 0, 0, legacy_settings, profile=profile,
        )
        row = next(row for row in diagnostics if "meta" not in row)
        assert row["reject_reason"] == "missing_pos_inflection_descriptor_or_symbol"
