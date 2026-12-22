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

def test_actual_filter_distinguishes_all_filtered_from_no_input():
    from PIL import Image
    from picture_capture import paddle_headwords_core as core
    from picture_capture.models import AppSettings
    from picture_capture.ocr.headword_models import OCRRecord

    settings = AppSettings(ocr_language="spa", paddle_rec_score_threshold=.95)
    with Image.new("RGB", (160,120), "white") as image, observe_runtime() as evidence:
        assert core.filter_headword_records(
            [OCRRecord("arbol m. tree", .2, (2,20,135,35))],
            image,45,12,settings)[1] == []
        assert core.filter_headword_records([],image,45,12,settings)[1] == []
    data = evidence.export()
    assert data["outcomes"]["confidence_lines_before:paddle"] == 1
    assert data["outcomes"]["confidence_lines_removed:paddle"] == 1
    assert data["outcomes"]["confidence_all_filtered:paddle"] == 1
    assert data["outcomes"]["confidence_no_input:paddle"] == 1
    assert any(row["site"] == "paddle:confidence_filter_nonempty_input"
               and row["value"] == .95
               for row in data["fields"]["paddle_rec_score_threshold"])


def test_actual_exact_pair_bypasses_fuzzy_scoring_but_near_text_reaches_it():
    from picture_capture import paddle_headwords_core as core

    def row(word, y):
        return {"normalized_headword":word, "text":word, "accepted":True,
                "confidence":.92, "score":7., "_axis_v":y, "source_x":12,
                "source_y":y, "box":(12,y-4,85,y+15),
                "features":{"at_left":True,"structural_cue":True}}

    with observe_runtime() as exact:
        core._pair_ocr_candidates([row("atlas",40)],[row("atlas",41)],10,.55)
    with observe_runtime() as fuzzy:
        core._pair_ocr_candidates([row("atlas",40)],[row("atias",41)],10,.55)
    assert exact.export()["outcomes"]["local_pairing_no_fuzzy_edges"] == 1
    assert fuzzy.export()["outcomes"]["local_fuzzy_scored_edges"] == 1
    assert any(r["site"] == "local_pairing:fuzzy_gate_reached"
               for r in fuzzy.export()["fields"]["paddle_alignment_min_similarity"])
    assert not any(r["site"] == "local_pairing:fuzzy_gate_reached"
                   for r in exact.export()["fields"]["paddle_alignment_min_similarity"])


def test_actual_visual_rescue_guards_distinguish_reported_from_reached_thresholds():
    from picture_capture import paddle_headwords_core as core
    from picture_capture.models import AppSettings

    settings = AppSettings(profile_tail_structure_version=1,
                           profile_tail_allow_visual_rescue=True,
                           paddle_boldness_ratio=1.3, paddle_rec_score_threshold=.4)
    def call():
        return core._ordinary_strong_edge_visual_rescue(
            settings, SimpleNamespace(normalized="atlas"), at_left=True,
            below_header=True, boldness_ratio=2.,height_ratio=1.,confidence=.9,
            looks_like_continuation=False,marker_noise=False)
    with observe_runtime() as evidence:
        assert call()
        settings.profile_tail_allow_visual_rescue = False
        assert not call()
    data = evidence.export()
    assert data["outcomes"]["visual_rescue_numeric_gate_calls"] == 1
    assert data["outcomes"]["visual_rescue_numeric_gate_pass"] == 1
    assert data["outcomes"]["visual_rescue_skipped_numeric_gate"] == 1
    assert any(row["site"] == "visual_rescue_reached:visible_profile_specificity"
               and row["value"] == 1.3 for row in data["fields"]["paddle_boldness_ratio"])

def test_extended_actual_auto_tracking_and_denoise_owners():
    from PIL import Image
    from picture_capture.models import AppSettings
    from picture_capture.ordinary import auto_layout_policy
    from picture_capture.geometry import column_tracking_math
    from picture_capture.preprocess import analysis_image
    from dataclasses import replace
    from study_parameter_schema import AUTO_FIELDS
    import numpy as np

    settings = AppSettings(ordinary_auto_layout=False, analysis_denoise_enabled=False)
    with Image.new("RGB", (100,100), "white") as image, observe_runtime() as evidence:
        current, applied = auto_layout_policy.ordinary_page_layout_settings(
            image, settings, replace_fn=replace,
            field_switches=tuple((f, "ordinary_auto_"+f) for f in AUTO_FIELDS))
        assert current is not settings and not applied
        dims = column_tracking_math._column_tracking_dimensions(100,1000,settings)
        ink = np.zeros((100,100), dtype=bool)
        ink[50,50] = True
        result = analysis_image.build_analysis_image(image, settings, ink_mask=ink)
        result.close()
    data = evidence.export()
    assert data["fields"]["ordinary_auto_layout"][0]["value"] is False
    assert data["fields"]["column_track_radius"][0]["value"] == dims[0]
    assert data["outcomes"]["denoise_compute_calls"] == 1
    assert data["outcomes"]["denoise_removed_pixel_occurrences"] == 0
    assert any(row["value"] == "off" for row in data["fields"]["analysis_denoise_strength"])


def test_extended_scale_and_cjk_actual_return_evidence():
    from PIL import Image
    from picture_capture.models import AppSettings
    from picture_capture.layout import scale_experiment
    from picture_capture import paddle_headwords_core as core
    import numpy as np

    settings = AppSettings(layout_scale_enabled=False, profile_cjk_right_context_enabled=True,
                           profile_cjk_right_context_width_percent=100)
    sentinel = object()
    with Image.new("RGB",(100,100),"white") as image, observe_runtime() as evidence:
        result = scale_experiment.detect_at_scale(image,settings,None,lambda *a: sentinel)
        assert result == (sentinel,1.0)
        metrics = core._cjk_right_context_metrics(np.full((100,100),255,dtype=np.uint8),
                                                  (20,40),20,settings)
    data = evidence.export()
    assert data["fields"]["layout_scale_enabled"][0]["value"] == 1.0
    assert data["fields"]["layout_scale_columns"] == []
    assert data["outcomes"]["cjk_context_calls"] == 1
    if metrics["available"]:
        value = data["fields"]["profile_cjk_right_context_width_percent"][0]["value"]
        assert value["width_px"] == metrics["width_px"]
    else:
        assert data["fields"]["profile_cjk_right_context_width_percent"] == []

def test_phase45_actual_fixed_mask_and_roi_are_observed():
    import numpy as np
    from picture_capture.models import AppSettings
    from picture_capture.layout import detector_legacy
    from picture_capture.ocr import boundary_measurements
    settings = AppSettings(analysis_threshold_mode="fixed", darkness_threshold=300,
                           paddle_separator_roi_width_ratio=50, paddle_separator_column_margin=5)
    gray = np.array([[99,100,101]],dtype=np.uint8)
    with observe_runtime() as e:
        mask = detector_legacy.analysis_ink_mask(gray,settings)
        bounds = boundary_measurements.separator_analysis_x_bounds(100,settings)
    assert mask.tolist() == [[True,False,False]]
    doc=e.export()
    assert any(r["value"] == 100 for r in doc["fields"]["darkness_threshold"])
    assert any(r["value"] == list(bounds) for r in doc["fields"]["paddle_separator_roi_width_ratio"])
    assert doc["outcomes"]["layout_mask_calls"] == 1


def test_phase45_gap_gate_early_exit_not_claimed_as_gap_threshold_execution():
    import numpy as np
    from picture_capture.refinement import ink_safe_separator
    gray = np.full((40,20),255,dtype=np.uint8)
    with observe_runtime() as e:
        y,info = ink_safe_separator.refine_to_verified_white_gap(gray,20,20,20)
        assert y == 20 and info["gap_reason"] == "already_ink_safe"
    doc=e.export()
    assert doc["fields"]["separator_y_ink_safe_gap_ink_ratio"] == []
    assert doc["fields"]["separator_y_ink_safe_existing_ink_ratio"]
    gray[20,:]=0
    with observe_runtime() as e:
        y,info=ink_safe_separator.refine_to_verified_white_gap(gray,20,20,20)
        assert y != 20 and info["gap_reason"] == "verified_gap"
    assert e.export()["fields"]["separator_y_ink_safe_gap_ink_ratio"]


def test_phase45_final_geometry_is_canonical_output_not_requested_values():
    e=RuntimeEvidence()
    e.final_geometry(SimpleNamespace(column_starts=[10,60],column_widths=[40,30],top=5,bottom=99))
    f=e.export()["fields"]
    assert f["columns"][0]["value"] == 2
    assert f["manual_x"][0]["value"] == [10,60]
    assert f["gutter"][0]["value"] == [10]
    assert f["start_y"][0]["value"] == 5
    assert f["body_indent"] == []

def test_phase47_vb_white_branch_bypasses_fallback_thresholds():
    import numpy as np
    from picture_capture import processing_core as core
    pixels=np.full((50,60),765,dtype=np.uint16)
    kwargs=dict(column_width=30,direction=1,row_height=10,upward_ratio=1.,
                ordinary_right_divisor=1.,darkness_threshold=300,
                white_threshold_high=999,white_threshold_low=700,
                whitespace_adjustment=0,top=0,x_min=0,x_max=59)
    with observe_runtime() as e:
        y,info=core._legacy_find_separator_y(pixels,5,25,**kwargs)
    assert info["reason"]=="vb_full_white" and y==24
    doc=e.export()
    assert doc["fields"]["white_threshold_high"]==[]
    assert doc["fields"]["white_threshold_low"]==[]
    assert doc["fields"]["ordinary_right_divisor"]
    pixels[15:25,6]=0
    with observe_runtime() as e:
        y,info=core._legacy_find_separator_y(pixels,5,25,**kwargs)
    assert info["reason"]=="vb_brightness_fallback"
    assert e.export()["outcomes"]["vb_brightness_fallback_calls"]==1
    assert e.export()["fields"]["white_threshold_low"]


def test_phase47_recognition_band_ratio_does_not_control_explicit_width():
    from PIL import Image
    from picture_capture import processing_core as geometry_core
    from picture_capture import paddle_headwords_core as core
    from picture_capture.models import AppSettings
    settings=AppSettings(columns=1,manual_x=0,column_width=100,start_y=0,
                         follow_column_deformation=False,paddle_band_left_margin=0,
                         paddle_band_width_ratio=50)
    with Image.new("RGB",(100,60),"white") as image:
        geometry=geometry_core.derive_geometry(image,settings)
        with observe_runtime() as e:
            band,_,_=core.unwrap_column_band(image,geometry,0,settings)
            try:
                assert band.width==50
            finally:
                band.close()
            band,_,_=core.unwrap_column_band(image,geometry,0,settings,source_width=80)
            try:
                assert band.width==80
            finally:
                band.close()
    doc=e.export()
    assert doc["fields"]["paddle_band_width_ratio"][0]["value"]==[50,60]
    assert doc["outcomes"]["ocr_explicit_width_band_calls"]==1


def test_phase47_header_disabled_and_normal_valley_report_actual_result():
    import numpy as np
    from picture_capture.models import AppSettings
    from picture_capture.ocr import boundary_measurements
    from picture_capture.refinement import separator_y
    gray=np.full((60,40),255,dtype=np.uint8)
    gray[5,:]=0
    settings=AppSettings(paddle_auto_header_rule=False,paddle_separator_search_ratio=.3,
                         paddle_separator_band_radius=2,paddle_refine_separator_y=True)
    with observe_runtime() as e:
        assert boundary_measurements.header_cutoff(gray,settings,1.)==0
        _,details=separator_y.refine_separator_y(gray,30,20,settings)
    doc=e.export()
    assert doc["fields"]["paddle_header_rule_ink_ratio"]==[]
    assert doc["fields"]["paddle_header_rule_margin"]==[]
    assert any(r["value"]==details["search_radius"]
               for r in doc["fields"]["paddle_separator_search_ratio"])
    assert any(r["value"]==details["band_radius"]
               for r in doc["fields"]["paddle_separator_band_radius"])
