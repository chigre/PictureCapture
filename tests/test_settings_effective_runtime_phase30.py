"""Phase 30: batched source-consumer sensitivity witnesses."""
from dataclasses import replace
from types import SimpleNamespace
import pytest
from PIL import Image
from picture_capture.models import AppSettings
from picture_capture.ordinary.auto_layout_policy import ordinary_page_layout_settings
from picture_capture.profile import semantics
from picture_capture.ocr import symbol_inventory, visual_rescue_policy, boundary_measurements
from picture_capture.illustration.candidate_size import illustration_candidate_min_dimensions
from picture_capture.preprocess.adaptive_denoise import resolve_denoise_strength

AUTO_FIELDS = tuple((name, "ordinary_auto_" + name) for name in (
    "columns", "start_y", "manual_x", "column_width", "gutter", "character_height", "row_padding",
))

@pytest.mark.parametrize("field,switch", AUTO_FIELDS)
def test_auto_layout_switches_and_measured_padding(monkeypatch, field, switch):
    from picture_capture.layout import detection
    settings = replace(AppSettings(ordinary_auto_layout=True),
                       **{name: False for _, name in AUTO_FIELDS})
    values = {name: int(getattr(settings, name)) + 11 for name, _ in AUTO_FIELDS}
    calls = []
    estimate = SimpleNamespace(**values, method="reliable_fusion")
    def detector(image, current):
        calls.append(current)
        return estimate
    monkeypatch.setattr(detection, "detect_layout_parameters", detector)
    with Image.new("RGB", (60, 80)) as image:
        run = lambda s: ordinary_page_layout_settings(image, s, replace_fn=replace, field_switches=AUTO_FIELDS)
        selected = replace(settings, **{switch: True})
        assert run(replace(selected, ordinary_auto_layout=False))[1] == {}
        assert run(settings)[1] == {} and not calls
        result, applied = run(selected)
        assert applied == {field: values[field]}
        assert getattr(result, field) == values[field]
        assert getattr(selected, field) != getattr(result, field)
        for other, _ in AUTO_FIELDS:
            if other != field:
                assert getattr(result, other) == getattr(selected, other)
        if field == "columns":
            assert calls[-1].layout_columns_policy == "detect"
        if field == "row_padding":
            estimate.method = "projection_fallback"
            result, applied = run(selected)
            assert not applied and result.row_padding == selected.row_padding

def test_page_template_modes_and_ab():
    settings = AppSettings(profile_header_mode="present", profile_header_percent=12,
                           profile_footer_mode="present", profile_footer_percent=7,
                           profile_side_content_mode="outer", profile_page_pair_mode="alternate",
                           profile_first_page_variant="B", profile_side_percent_a=4,
                           profile_side_percent_b=16, profile_side_percent=9)
    effective = semantics.effective_page_settings(settings, (500, 1000))
    assert (effective.start_y, effective.bottom_y) == (120, 930)
    assert not effective.paddle_auto_header_rule and effective.crop_to_bottom_y
    auto = semantics.effective_page_settings(
        replace(settings, profile_header_mode="auto", profile_footer_mode="none"), (500, 1000))
    assert auto.paddle_auto_header_rule and not auto.crop_to_bottom_y
    assert auto.start_y == settings.start_y
    assert semantics.excluded_source_side(settings, 0) == "right"
    assert semantics.excluded_source_side(settings, 1) == "left"
    assert semantics.excluded_source_side_percent(settings, 0) == 16
    assert semantics.excluded_source_side_percent(settings, 1) == 4
    same = replace(settings, profile_page_pair_mode="same")
    assert semantics.page_variant(same, 1) == "A"
    assert semantics.excluded_source_side_percent(same, 1) == 4
    fixed = replace(settings, profile_side_content_mode="left")
    assert semantics.excluded_source_side(fixed, 0) == "left"
    assert semantics.excluded_source_side_percent(fixed, 0) == 9
    assert semantics.excluded_source_side(replace(fixed, profile_side_content_mode="none"), 0) is None

@pytest.mark.parametrize("family", ["pos", "inflection", "variant", "pronunciation", "descriptor"])
def test_each_explicit_tail_family_and_legacy_gate(family):
    parsed = SimpleNamespace(has_pos=True, has_inflection=True, variants=("variant",),
                             parser_trace=("pronunciation:present",), has_descriptor=True)
    settings = AppSettings(profile_tail_structure_version=1,
                           profile_tail_allow_pos=True, profile_tail_allow_inflection=True,
                           profile_tail_allow_variant=True, profile_tail_allow_pronunciation=True,
                           profile_tail_allow_descriptor=True)
    select = visual_rescue_policy.selected_tail_structure_evidence
    names, info = select(settings, parsed)
    assert set(names) == {"pos", "inflection", "variant", "pronunciation", "descriptor"}
    changed = replace(settings, **{"profile_tail_allow_"+family: False})
    names, info = select(changed, parsed)
    assert family not in names and info["available_"+family] and not info["selected_"+family]
    assert set(select(replace(changed, profile_tail_structure_version=0), parsed)[0]) == {"pos", "inflection", "descriptor"}
    assert "pos" not in select(settings, parsed, pos_allowed_by_rules=False)[0]

def test_symbol_inventory_roles_and_template_gates():
    profile = SimpleNamespace(symbol_inventory={}, entry_leading_symbols=(),
                              uses_parser=lambda name: False)
    settings = AppSettings(profile_parser_controls_version=1, profile_symbol_inventory_version=1,
                           profile_allow_marker_prefix=True, profile_cjk_allow_bracketed_headword=True,
                           profile_entry_marker_symbols="○", profile_bracket_open_symbols="【",
                           profile_symbol_template_version=1, profile_symbol_template_mode="combined")
    resolve = lambda s: symbol_inventory.configured_symbol_inventory(
        s, profile, split_symbols_fn=lambda text: tuple(text),
        visual_samples_fn=lambda _: [{"role": "entry_marker"}, {"role": "bracket_open"}],
        symbol_families={})
    result = resolve(settings)
    assert result["entry_markers"] == ("○",) and result["bracket_openers"] == ("【",)
    assert len(result["visual_templates"]) == 2
    marker_off = resolve(replace(settings, profile_symbol_inventory_enabled=False))
    assert not marker_off["entry_markers"] and marker_off["bracket_openers"] == ("【",)
    assert [s["role"] for s in marker_off["visual_templates"]] == ["bracket_open"]
    assert not resolve(replace(settings, profile_symbol_template_mode="off"))["visual_templates"]
    assert not resolve(replace(settings, profile_symbol_template_version=0))["visual_templates"]
    custom = resolve(replace(settings, profile_symbol_template_mode="template_first",
                             profile_symbol_template_group_mode="literal",
                             profile_symbol_template_threshold=.99,
                             profile_symbol_lane_tolerance_percent=150,
                             profile_symbol_lane_required=False,
                             profile_symbol_visual_rescue_enabled=False))
    assert custom["visual_template_mode"] == "template_first"
    assert custom["visual_template_group_mode"] == "literal"
    assert custom["visual_template_threshold"] == .95
    assert custom["lane_tolerance_percent"] == 120
    assert not custom["lane_required"] and not custom["visual_rescue"]

def test_illustration_dimensions_are_in_analysis_pixels():
    settings = AppSettings(illustration_detect_min_width=10, illustration_detect_min_height=20,
                           illustration_detect_size_unit="%")
    assert illustration_candidate_min_dimensions(settings, 500, 300) == (50, 60)
    assert illustration_candidate_min_dimensions(replace(settings, illustration_detect_size_unit="px"), 500, 300) == (10, 20)

def test_denoise_precedence():
    settings = AppSettings(analysis_denoise_enabled=True, analysis_denoise_strength="strong")
    assert resolve_denoise_strength(settings) == "strong"
    assert resolve_denoise_strength(replace(settings, analysis_denoise_enabled=False)) == "off"
    assert resolve_denoise_strength(replace(settings, analysis_denoise_strength="invalid")) == "auto"

def test_refinement_roi_bounds():
    settings = AppSettings(paddle_separator_column_margin=10, paddle_separator_roi_width_ratio=50)
    roi = boundary_measurements.separator_analysis_x_bounds
    assert roi(200, settings) == (10, 100)
    assert roi(200, replace(settings, paddle_separator_roi_width_ratio=100)) == (10, 190)
    assert roi(200, replace(settings, paddle_separator_column_margin=0)) == (0, 100)
    assert roi(8, settings) == (0, 8)

def test_lens_zero_confidence_and_timeout_pass_through(monkeypatch):
    from picture_capture import ocr_channel
    observed = []
    def lens(image, **kwargs):
        observed.append(kwargs)
        return [("word", kwargs["default_confidence"], (1, 1, 5, 5))], "word", "stub"
    monkeypatch.setattr(ocr_channel, "run_google_lens", lens)
    settings = AppSettings(paddle_lens_default_confidence=0.0, paddle_lens_timeout=0,
                           ocr_language="ita", paddle_lens_language="eng")
    with Image.new("RGB", (10, 10), "white") as image:
        session = ocr_channel.OcrChannelSession(settings)
        session.run_lens_records(image)
        assert observed[-1] == {"language": "ita", "timeout": 0, "default_confidence": 0.0}
        session.run_lens_records(image, language="fra", timeout=15, default_confidence=.1)
        assert observed[-1] == {"language": "fra", "timeout": 15, "default_confidence": .1}

def test_manual_final_outcomes_validate_word_and_engine():
    from picture_capture.ocr.review_manual_selection import verify_manual_outcomes
    row = {"candidate_id": "human", "selected": True, "word": "corrected", "final_engine": "paddle"}
    decision = {"human": {"selected": True, "word": "corrected", "engine": "paddle"}}
    verify_manual_outcomes([row], decision)
    with pytest.raises(RuntimeError, match="人工文字"):
        verify_manual_outcomes([dict(row, word="automatic")], decision)
    with pytest.raises(RuntimeError, match="人工引擎"):
        verify_manual_outcomes([dict(row, final_engine="lens")], decision)
