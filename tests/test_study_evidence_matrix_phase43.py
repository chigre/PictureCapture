"""Phase 43 synthetic evidence-matrix cases; no actual page sensitivity."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from study_evidence_matrix import compare_page
from study_runtime_evidence import RuntimeEvidence


def pred(field, value, rows, word="a"):
    evidence = RuntimeEvidence()
    for site, data, kind, count in rows:
        for _ in range(count):
            evidence.observe(field, site, data, evidence=kind)
    return {"runtime_evidence": evidence.export(),
            "detector_input_study_values": {field:value},
            "markers":[{"source_xy":[0,0],"word":word}]}


def test_auto_switch_change_without_return_change_is_not_effective_change():
    f = "ordinary_auto_row_padding"
    a = pred(f, False,[("ordinary_auto:field_result",dict(selected=False,master=True,
                       applied=False,value=5),"observed_return",1)])
    b = pred(f, True,[("ordinary_auto:field_result",dict(selected=True,master=True,
                      applied=False,value=5),"observed_return",1)])
    c = compare_page(a,b,f)
    assert c["status"] == "same_observed_values"
    assert c["tiers"]["context"]["status"] == "values_differ"
    assert c["same_coordinate_and_word_multiset"]


def test_derived_change_is_not_reached_gate_change():
    f = "paddle_alignment_min_similarity"
    a = pred(f,.4,[("local_pairing:fuzzy_score_floor",.34,"derived_from_call",1)])
    b = pred(f,.8,[("local_pairing:fuzzy_score_floor",.608,"derived_from_call",1)])
    c = compare_page(a,b,f)
    assert c["status"] == "derived_only"
    assert c["tiers"]["derived"]["status"] == "values_differ"


def test_cjk_requested_width_differs_but_actual_sampled_pixels_same():
    f = "profile_cjk_right_context_width_percent"
    a = pred(f,80,[("cjk_context:sampled_width",dict(effective_percent=80,width_px=8),
                   "observed_return",1)])
    b = pred(f,100,[("cjk_context:sampled_width",dict(effective_percent=100,width_px=8),
                    "observed_return",1)])
    c = compare_page(a,b,f)
    assert c["status"] == "same_observed_values"
    assert c["tiers"]["derived"]["status"] == "values_differ"


def test_same_sets_different_counts_do_not_hide_execution_changes():
    f = "column_track_radius"
    a = pred(f,1,[("column_tracking:analysis_pixels",8,"observed_return",1)])
    b = pred(f,2,[("column_tracking:analysis_pixels",8,"observed_return",3)])
    c = compare_page(a,b,f)
    assert c["status"] == "same_observed_values"
    assert c["tiers"]["observed"]["changed_count_or_value_sites"]


def test_noop_changed_word_is_reproducibility_warning_input_unchanged():
    f = "paddle_min_candidate_score"
    c = compare_page(pred(f,1,[]),pred(f,1.0,[],word="b"),f)
    assert c["status"] == "entry_unchanged"
    assert c["same_coordinate_multiset"] and not c["same_coordinate_and_word_multiset"]


def test_context_only_and_coverage_changes_are_separate():
    f = "profile_cjk_right_context_enabled"
    a = pred(f,True,[("paddle:cjk_candidate_input",True,"call_input_with_relevant_rows",1)])
    b = pred(f,False,[("paddle:cjk_candidate_input",False,"call_input_with_relevant_rows",1)])
    assert compare_page(a,b,f)["status"] == "context_only"
    f = "layout_scale_row_padding"
    a = pred(f,False,[])
    b = pred(f,True,[("layout_scale:returned_field",dict(selected=True,value=4),"observed_return",1)])
    assert compare_page(a,b,f)["status"] == "observed_coverage_differs"
