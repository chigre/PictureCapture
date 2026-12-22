"""Synthetic evidence contracts; not native scan sensitivity."""
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from study_runtime_evidence import RuntimeEvidence, compare_evidence, compare_markers, observe_runtime


def test_fuzzy_floor_and_fusion_clamp_have_equivalent_value_sets():
    a,b = RuntimeEvidence(), RuntimeEvidence()
    for evidence, similarity, ratio in ((a,.2,.85),(b,.4,1.2)):
        evidence.pairing_result(20,similarity,[{"alignment_method":"sequence_exact"}])
        evidence.fusion_call([1],[2],SimpleNamespace(character_height=26,
                             paddle_alignment_y_tolerance_ratio=ratio),None)
    assert compare_evidence(a.export(),b.export(),"paddle_alignment_min_similarity")["status"] == "same_observed_value_sets"
    assert compare_evidence(a.export(),b.export(),"paddle_alignment_y_tolerance_ratio")["status"] == "same_observed_value_sets"
    b.pairing_result(30,.8,[])
    assert compare_evidence(a.export(),b.export(),"paddle_alignment_min_similarity")["status"] == "observed_values_differ"


def test_missing_sites_are_not_certified_dead_and_empty_filter_is_not_gate_proof():
    a,b = RuntimeEvidence(), RuntimeEvidence()
    a.filter_result(SimpleNamespace(),"paddle",[])
    assert compare_evidence(a.export(),b.export(),"paddle_rec_score_threshold")["status"] == "not_observed"
    a.layout_result([{"max_move":3,"clamped":False,"protected_stroke_max_y":4}])
    assert compare_evidence(a.export(),b.export(),"separator_y_max_shift_ratio")["status"] == "site_coverage_differs"


def test_filter_reports_actual_rounded_visual_thresholds_and_separate_bypass_counts():
    a = RuntimeEvidence()
    settings = SimpleNamespace(paddle_rec_score_threshold=.2,paddle_min_candidate_score=1.,
                               paddle_boldness_ratio=1.12)
    a.filter_result(settings,"paddle",[{"features":{"visual_rescue_confidence_threshold":.55,
        "visual_rescue_boldness_threshold":1.22,"visual_rescue_threshold_source":"legacy",
        "cjk_single_accept":True,"forced_accept":True}}, {"parser_stage":"chinese_visual_projection_rescue"}])
    data = a.export()
    assert {row["value"] for row in data["fields"]["paddle_rec_score_threshold"]} == {.2,.55}
    assert data["outcomes"]["paddle:cjk_single_accept"] == 1
    assert data["outcomes"]["paddle:forced_accept"] == 1


def test_multiset_comparison_keeps_duplicates_and_spelling_separate():
    a = [{"source_xy":[0,0],"word":"a"},{"source_xy":[0,0],"word":"a"}]
    b = [{"source_xy":[0,0],"word":"b"}]
    assert compare_markers(a,b)["removed_coordinate_occurrences"] == 1
    assert not compare_markers(a,b)["same_coordinate_multiset"]
    assert compare_markers(a[:1],b)["same_coordinate_multiset"]
    assert not compare_markers(a[:1],b)["same_coordinate_and_word_multiset"]


def test_scoped_observer_restores_actual_call_owners_on_exception(monkeypatch):
    from picture_capture import paddle_headwords_core as core, processing
    from picture_capture.quality import detection_entry_fusion
    def pair(p,t,tolerance,min_similarity=.55):
        return [{"alignment_method":"sequence_exact"}]
    monkeypatch.setattr(core,"_pair_ocr_candidates",pair)
    original = (core.filter_headword_records, core._pair_ocr_candidates,
                processing.refined_layout_entry_y_by_line,detection_entry_fusion.fuse_detection_entries)
    with pytest.raises(RuntimeError):
        with observe_runtime() as evidence:
            assert core._pair_ocr_candidates([],[],20,.55) == [{"alignment_method":"sequence_exact"}]
            assert evidence.export()["outcomes"]["pair:sequence_exact"] == 1
            raise RuntimeError("fixture")
    assert original == (core.filter_headword_records,core._pair_ocr_candidates,
                        processing.refined_layout_entry_y_by_line,detection_entry_fusion.fuse_detection_entries)
