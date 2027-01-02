"""Phase 23: source-consumer witnesses for pairing and cache dependencies."""
from dataclasses import replace
from types import SimpleNamespace

from PIL import Image

from picture_capture.models import AppSettings
from picture_capture.ocr import (
    lazy_secondary, pairing_arbitration, paddle_raw_cache_signature,
    tesseract_raw_cache,
)


def test_exact_sequence_anchor_and_replace_threshold():
    # Inject the existing pairing seam to isolate alignment policy from OCR and
    # geometry. The production sequence matcher still owns the actual decision.
    deps = SimpleNamespace(
        _candidate_axis_v=lambda row: row["y"],
        _alignment_key=lambda word: word,
        _lemma_similarity=lambda a, b: 0.5,
        _eligible_alignment_rows=lambda rows: rows,
        _candidate_pair_score=lambda p, t, tolerance: 0.6,
        _make_ocr_pair=lambda p, t, method: {
            "paddle_y": p["y"] if p else None,
            "tesseract_y": t["y"] if t else None,
            "method": method,
        },
    )
    pair = pairing_arbitration._pair_ocr_candidates
    p = [{"normalized_headword": "alpha", "y": 10}]
    exact = [{"normalized_headword": "alpha", "y": 1000}]
    assert len(pair(deps, p, exact, 4, 1.0)) == 2
    assert pair(deps, p, [{"normalized_headword": "alpha", "y": 12}], 4, 1.0)[0]["method"] == "sequence_exact"
    different = [{"normalized_headword": "alfa", "y": 12}]
    assert pair(deps, p, different, 4, 0.55)[0]["method"] == "sequence_y_similar"
    assert len(pair(deps, p, different, 4, 1.0)) == 2
    distant = [{"normalized_headword": "alfa", "y": 100}]
    assert len(pair(deps, p, distant, 4, 0.55)) == 2


def test_lazy_secondary_all_gates():
    rows = [{"accepted": True, "confidence": 0.92, "pos_cue": True},
            {"accepted": True, "confidence": 1.0, "pos_cue": True}]
    options = dict(enabled=True, paddle_enabled=True, tesseract_enabled=True,
                   rescue_enabled=False, arbitration_enabled=False, lens_mode="off")
    check = lazy_secondary.can_skip_tesseract_diagnostic_column
    assert check(rows, **options)
    for key, value in (("enabled", False), ("paddle_enabled", False),
                       ("tesseract_enabled", False), ("rescue_enabled", True),
                       ("arbitration_enabled", True), ("lens_mode", "diagnostic")):
        assert not check(rows, **dict(options, **{key: value}))
    assert not check(rows[:1], **options)
    assert not check([dict(rows[0], confidence=0.919), rows[1]], **options)
    assert not check([dict(rows[0], pos_cue=False), rows[1]], **options)


def test_raw_signature_distinguishes_input_from_candidate_settings():
    settings = AppSettings()
    geometry = SimpleNamespace(transform=SimpleNamespace(kind="identity"),
                               column_paths=[], top=0, bottom=20,
                               column_widths=[40])
    with Image.new("RGB", (40, 20)) as image:
        def signature(s, device="cpu"):
            return paddle_raw_cache_signature.cache_signature(
                image, geometry, s, image_fingerprint=lambda _: "same-pixels",
                paddle_language=lambda _: "en", raw_threshold=0.1, resolved_device=device)
        original = signature(settings)
        for key, value in (("paddle_rec_score_threshold", 0.8),
                           ("paddle_min_candidate_score", 3.0),
                           ("paddle_boldness_ratio", 1.5),
                           ("paddle_alignment_min_similarity", 0.9),
                           ("paddle_device", "gpu")):
            assert signature(replace(settings, **{key: value})) == original
        for key, value in (("paddle_max_input_side", 1500),
                           ("paddle_preprocessing", "grayscale"),
                           ("paddle_use_textline_orientation", True),
                           ("paddle_ocr_version", "PP-OCRv5")):
            assert signature(replace(settings, **{key: value})) != original
        assert signature(settings, device="gpu") != original


def test_tesseract_key_tracks_effective_psms():
    key = tesseract_raw_cache._engine_key
    kwargs = dict(language="eng", executable="tesseract", auto_psm=True,
                  fixed_psm=6, vertical=False, engine_status={"version": "5"},
                  line_merge_y_ratio=0.7)
    assert key("same-input", **kwargs) == key(
        "same-input", **dict(kwargs, fixed_psm=4))
    assert key("same-input", **kwargs) != key(
        "other-cache-source-contract", **kwargs)
    vertical = dict(kwargs, vertical=True)
    assert key("same-input", **vertical) == key(
        "same-input", **dict(vertical, auto_psm=False, fixed_psm=11))
    fixed = dict(kwargs, auto_psm=False)
    assert key("same-input", **fixed) != key(
        "same-input", **dict(fixed, fixed_psm=4))
    assert key("same-input", **dict(fixed, fixed_psm=0)) == key(
        "same-input", **dict(fixed, fixed_psm=3))
    assert key("same-input", **kwargs) != key(
        "same-input", **dict(kwargs, line_merge_y_ratio=0.9))
