"""#562 full Paddle/Tesseract/Lens sequence pairing and voting boundary."""
from __future__ import annotations

from dataclasses import fields
from types import SimpleNamespace
import subprocess
import sys

import pytest

from picture_capture import paddle_headwords_core as core
from picture_capture.ocr import pairing_arbitration as owner
from picture_capture.models import AppSettings


def candidate(word, y, *, accepted=True, conf=.92, score=7.0):
    return {
        "normalized_headword": word, "raw_headword": word, "corrected_headword": word,
        "text": word, "box": (12, y - 4, 85, y + 15),
        "accepted": accepted, "confidence": conf, "score": score,
        "_axis_v": y, "source_x": 12, "source_y": y,
        "features": {"at_left": True, "structural_cue": True},
    }


def test_leaf_import_never_initializes_heavy_core_gui_paddle():
    subprocess.run([sys.executable, "-c", """
import sys
from picture_capture.ocr.pairing_arbitration import OcrPairingDeps
assert 'picture_capture.paddle_headwords_core' not in sys.modules
assert 'picture_capture.paddle_headwords' not in sys.modules
assert 'picture_capture.app' not in sys.modules
assert 'paddle' not in sys.modules
"""], check=True)


def test_dependency_snapshot_includes_original_matching_patch_seams():
    actual = {f.name for f in fields(owner.OcrPairingDeps)}
    assert len(actual) == 18
    assert {"_candidate_axis_v", "_candidate_rows", "_pair_ocr_candidates",
            "_arbitrate_pair", "_agreement_summary", "_lemma_similarity"} <= actual
    snap = core._ocr_pairing_deps()
    assert snap._arbitrate_pair is core._arbitrate_pair
    assert snap._candidate_axis_v is core._candidate_axis_v


def test_unicode_lemma_key_preserves_han_and_strips_diacritic():
    assert core._alignment_key("Ár-bol 汉字") == "arbol汉字"
    assert core._lemma_similarity("书", "书") == 1.0
    assert core._lemma_similarity("书", "字") < .82
    assert core._orthographic_similarity("niño", "nino") < 1.0


def test_pairing_missing_middle_record_does_not_shift_next_match():
    paddle = [candidate("atlas", 40), candidate("bonjour", 80),
              candidate("casa", 120)]
    tess = [candidate("atlas", 41), candidate("casa", 121)]
    pairs = core._pair_ocr_candidates(paddle, tess, tolerance=10)
    assert len(pairs) == 3
    assert sum(x.get("paddle_y") is not None and x.get("tesseract_y") is not None
               for x in pairs) == 2
    middle = next(x for x in pairs if x.get("paddle_lemma") == "bonjour")
    assert middle["tesseract_y"] is None
    trailing = next(x for x in pairs if x.get("paddle_lemma") == "casa")
    assert trailing["tesseract_lemma"] == "casa"
    assert trailing["alignment_method"] == "sequence_exact"


def test_pair_alignment_captures_live_similarity_override(monkeypatch):
    p, t = candidate("alpha", 60), candidate("beta", 60)
    monkeypatch.setattr(core, "_lemma_similarity", lambda left, right: .75)
    assert core._candidate_pair_score(p, t, tolerance=10) == pytest.approx(.82)
    pair = core._make_ocr_pair(p, t, "manual")
    assert pair["lemma_similarity"] == .75
    assert pair["alignment_method"] == "manual"


def test_lens_enrichment_attaches_matching_third_vote_and_retains_unmatched():
    pairs = core._pair_ocr_candidates(
        [candidate("atlas", 40)], [candidate("atlas", 41)], tolerance=12)
    result = core._pair_with_lens_candidates(
        pairs, [candidate("atlas", 42), candidate("other", 200)],
        tolerance=12, min_similarity=.55)
    assert len(result) == 2
    matched = next(p for p in result if p.get("paddle_lemma") == "atlas")
    unmatched = next(p for p in result if p.get("lens_lemma") == "other")
    assert matched["lens_y"] == 42
    assert matched["lens_alignment_method"] == "sequence_y_similar"
    assert unmatched["reason"] == "lens_only"
    assert unmatched["lens_y"] == 200


def test_explicit_diagnostic_lens_mode_does_not_silently_select_lens_only():
    pair = core._make_ocr_pair(None, None, "sequence_lens_only")
    core._copy_candidate_to_pair(pair, "lens", candidate("only", 64))
    settings = AppSettings()
    settings.paddle_lens_mode = "diagnostic"
    item = core._arbitrate_pair(pair, 0, 12, settings)
    assert item["selected"] is False
    assert item["final_engine"] == ""
    assert item["source_y"] == 64
    assert item["coordinate_space"] == "source_image_pixels"


def test_agreeing_dual_engine_keeps_acceptance_and_source_coordinates():
    p, t = candidate("alpha", 61), candidate("alpha", 62)
    pair = core._make_ocr_pair(p, t, "sequence_exact")
    result = core._arbitrate_pair(pair, 1, 15, AppSettings())
    assert result["selected"] is True
    assert result["decision_reason"] == "dual_agree_higher_quality"
    assert result["final_engine"] in {"paddle", "tesseract"}
    assert result["candidate_id"].startswith("c2-y")
    assert result["coordinate_space"] == "source_image_pixels"
    assert result["paddle"]["y"] == 61


def test_source_coordinate_reassignment_carries_coarse_and_anchor_as_one_engine():
    pair = core._make_ocr_pair(candidate("alpha", 60), None)
    pair["paddle_coarse_y"] = 58
    pair["paddle_anchor_y"] = 55

    class Geometry:
        def x_at(self, col, y):
            return col * 100 + y
        def canonical_to_source(self, x, y):
            return x + 1000, y + 2000

    item = {}
    core._apply_pair_engine_position(item, pair, "paddle", 2, 10, Geometry())
    assert item["source_x"] == 1260 and item["source_y"] == 2060
    assert item["coarse_source_y"] == 2058
    assert item["anchor_source_y"] == 2055
    assert item["_axis_v"] == 60 and item["_coarse_axis_v"] == 58


def test_agreement_excludes_original_y_fallback_and_non_headword_body_rows():
    pair = core._arbitrate_pair(
        core._make_ocr_pair(candidate("atlas", 31), candidate("atlas", 32)),
        0, 12, AppSettings())
    fallback = dict(pair)
    fallback["position_variant"] = "original"
    rejected = {
        "selected": False, "needs_review": False,
        "paddle": {"y": 90, "lemma": "noise", "accepted": False},
        "tesseract": {}, "lens": {},
    }
    summary = core._agreement_summary([pair, fallback, rejected])
    assert summary["candidate_union"] == 1
    assert summary["paired"] == 1 and summary["exact"] == 1
    assert summary["agreement"] == 1.0

def test_repeated_lemma_anchor_matches_nearest_physical_row():
    pairs = core._pair_ocr_candidates(
        [candidate("alpha", 20), candidate("alpha", 80), candidate("beta", 120)],
        [candidate("alpha", 81), candidate("beta", 121)], tolerance=8)
    assert [(p["paddle_y"], p["tesseract_y"]) for p in pairs] == [
        (20, None), (80, 81), (120, 121)]


@pytest.mark.parametrize("word,other", [("alpha", "alpha"), ("alphabet", "alphabeta"),
                                        ("汉字", "汉字")])
def test_high_similarity_cannot_pair_distant_rows(word, other):
    pairs = core._pair_ocr_candidates(
        [candidate(word, 20)], [candidate(other, 200)], tolerance=8)
    assert len(pairs) == 2
    assert all(p["paddle_y"] is None or p["tesseract_y"] is None for p in pairs)


def test_empty_alignment_keys_are_not_exact_consensus():
    pairs = core._pair_ocr_candidates(
        [candidate("", 20, accepted=False)], [candidate("", 21, accepted=False)], tolerance=8)
    assert len(pairs) == 2


def test_zero_coordinate_and_inclusive_position_window():
    pairs = core._pair_ocr_candidates(
        [candidate("alpha", 0), candidate("beta", 40)],
        [candidate("alpha", 20), candidate("beta", 61)], tolerance=8)
    assert [(p["paddle_y"], p["tesseract_y"]) for p in pairs] == [
        (0, 20), (40, None), (None, 61)]


def test_fuzzy_pairing_preserves_reading_order_and_cardinality(monkeypatch):
    p = [candidate("p1", 10), candidate("p2", 20)]
    t = [candidate("t1", 12), candidate("t2", 21)]
    scores = {("p1", "t1"): .65, ("p1", "t2"): .99,
              ("p2", "t1"): .64, ("p2", "t2"): .65}
    monkeypatch.setattr(core, "_candidate_pair_score",
                        lambda a, b, tol: scores[(a["normalized_headword"], b["normalized_headword"])])
    pairs = core._pair_ocr_candidates(p, t, tolerance=8)
    assert [(x["paddle_y"], x["tesseract_y"]) for x in pairs] == [(10, 12), (20, 21)]


def test_lens_distant_same_word_cannot_vote_on_local_pair():
    pairs = core._pair_ocr_candidates(
        [candidate("alpha", 20)], [candidate("alpha", 21)], tolerance=8)
    result = core._pair_with_lens_candidates(
        pairs, [candidate("alpha", 200)], tolerance=8, min_similarity=.55)
    assert len(result) == 2
    assert result[0]["lens_y"] is None
    assert result[1]["lens_y"] == 200 and result[1]["paddle_y"] is None


def test_lens_ordered_matching_does_not_steal_next_rows_only_partner():
    pairs = [core._make_ocr_pair(candidate("alpha", 10), None),
             core._make_ocr_pair(candidate("alpha", 30), None)]
    result = core._pair_with_lens_candidates(
        pairs, [candidate("alpha", 0), candidate("alpha", 12)],
        tolerance=8, min_similarity=.55)
    assert [(p["paddle_y"], p["lens_y"]) for p in result] == [(10, 0), (30, 12)]

def test_lens_punctuation_only_keys_do_not_attach_to_local_pair():
    local = core._make_ocr_pair(candidate("—", 40), None)
    pairs = core._pair_with_lens_candidates(
        [local], [candidate("...", 40)], tolerance=8, min_similarity=.55)
    assert len(pairs) == 2
    assert local["lens_y"] is None


def test_lens_missing_axis_is_not_manufactured_as_zero(monkeypatch):
    original = core._candidate_axis_v
    missing = candidate("orphan", 40)
    monkeypatch.setattr(core, "_candidate_axis_v",
                        lambda row: None if row is missing else original(row))
    pairs = core._pair_with_lens_candidates([], [missing], tolerance=8, min_similarity=.55)
    assert len(pairs) == 1
    assert pairs[0]["lens_y"] is None
    item = core._arbitrate_pair(pairs[0], 0, 12, AppSettings(paddle_lens_mode="full"))
    assert not item["selected"]
    assert item["final_engine"] == ""


@pytest.mark.parametrize("chosen", ["paddle", "tesseract"])
def test_chosen_engine_zero_axis_and_missing_coarse_stay_on_same_engine(chosen):
    p = candidate("atlas", 0 if chosen == "paddle" else 4,
                  score=9 if chosen == "paddle" else 3)
    t = candidate("atlas", 0 if chosen == "tesseract" else 4,
                  score=9 if chosen == "tesseract" else 3)
    pair = core._make_ocr_pair(p, t, "sequence_exact")
    pair[f"{chosen}_coarse_y"] = 0
    pair[f"{chosen}_anchor_y"] = None
    other = "tesseract" if chosen == "paddle" else "paddle"
    pair[f"{other}_coarse_y"] = 3
    pair[f"{other}_anchor_y"] = 2
    item = core._arbitrate_pair(pair, 0, 12, AppSettings())
    assert item["final_engine"] == chosen
    assert (item["_axis_v"], item["_coarse_axis_v"], item["_anchor_axis_v"]) == (0, 0, 0)
    assert item["source_y"] == 0


def test_explicit_tail_rejection_remains_visible_as_missing_structure():
    p = candidate("atlas", 40, accepted=False, score=7)
    p["reject_reason"] = "missing_selected_tail_structure"
    pair = core._make_ocr_pair(p, None)
    item = core._arbitrate_pair(pair, 0, 12, AppSettings())
    assert "MISSING_STRUCTURE" in item["issue_types"]
