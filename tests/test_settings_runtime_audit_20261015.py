"""Smoke-execute the whole-source parameter inventory in CI without GUI startup."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from picture_capture.models import AppSettings
from picture_capture.ui.settings import schema

ROOT = Path(__file__).resolve().parents[1]


def test_shared_y_shift_limit_persists_and_is_in_dedicated_tab(tmp_path):
    s = AppSettings(separator_y_max_shift_ratio=0.65)
    path = tmp_path / "settings.json"
    s.to_json(path)
    reopened = AppSettings.from_json(path)
    assert reopened.separator_y_max_shift_ratio == 0.65
    assert AppSettings().separator_y_max_shift_ratio == 0.45
    assert "separator_y_max_shift_ratio" in schema.SEPARATOR_Y_FIELDS
    assert "separator_y_max_shift_ratio" not in schema.OCR_ADVANCED_FIELDS


def test_help_panel_has_initial_wraplength():
    source = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    assert "_interactive_settings_panels.scrollable_settings_page(" in source
    owner = (ROOT / "src/picture_capture/ui/settings/interactive_panels.py").read_text(encoding="utf-8")
    label = owner[owner.index("help_body = ttk.Label("):]
    assert "wraplength=300" in label[:300]


def test_every_appsettings_value_roundtrips_through_json(tmp_path):
    """Exercise persistence for every dataclass field in a real runtime."""
    from dataclasses import asdict, fields
    initial = AppSettings()
    destination = tmp_path / "full_settings.json"
    initial.to_json(destination)
    reopened = AppSettings.from_json(destination)
    current = asdict(initial)
    restored = asdict(reopened)
    assert set(current) == set(restored)
    mismatches = {key: (value, restored[key])
                  for key, value in current.items() if restored[key] != value}
    assert not mismatches, mismatches


def test_audit_maps_all_fields_and_new_separator_controls(tmp_path):
    from dataclasses import fields
    import csv
    # The test runner only injects src/ into sys.path; import the audit
    # script by its repository path without requiring a scripts package.
    spec = importlib.util.spec_from_file_location(
        "settings_runtime_audit", ROOT / "scripts" / "audit_settings_runtime.py"
    )
    assert spec is not None and spec.loader is not None
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)

    field_names = {f.name for f in fields(AppSettings())}
    assert field_names == set(audit.field_defaults())
    assert field_names == set(audit.REVIEWED_OWNERS), (
        field_names - set(audit.REVIEWED_OWNERS), set(audit.REVIEWED_OWNERS) - field_names,
    )
    groups = audit.schema_locations(field_names)
    help_keys = audit.schema_help_keys()
    names = {
        "separator_y_ink_safe_max_fraction",
        "separator_y_ink_safe_ink_threshold",
        "separator_y_ink_safe_existing_ink_ratio",
        "separator_y_ink_safe_gap_ink_ratio",
    }
    for name in names:
        assert "SEPARATOR_Y_FIELDS" in groups[name]
        ui_path, status = audit.user_ui_path(groups[name])
        assert "横线Y精修" in ui_path and status == "static_schema_location"
        assert name in help_keys["SETTING_HELP"]
    # One real CLI invocation covers both the entry point and all matrix
    # evidence. Do not scan the entire source tree again in this process.
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "audit_settings_runtime.py"),
         "--out", str(tmp_path)],
        capture_output=True, text=True, check=True, timeout=90,
    )
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["all_appsettings_fields"] > 150
    assert summary["numeric_comparison_candidates"] > 0
    assert (tmp_path / "appsettings_field_matrix.csv").is_file()
    assert (tmp_path / "hardcoded_threshold_candidates.json").is_file()
    assert (tmp_path / "indirect_setting_access_candidates.json").is_file()
    assert summary["indirect_access_candidates"] > 0
    # No blanket 'runtime verified' labels: all paths record evidence.
    with (tmp_path / "appsettings_field_matrix.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(field_names)
    assert {row["name"] for row in rows} == field_names
    by_name = {row["name"]: row for row in rows}
    assert "quick_state.py:" in by_name["main_entry_x_ratio"]["main_quick_reference_sites"]
    assert "wizard_settings_assembly.py:" in by_name["profile_header_percent"]["profile_reference_sites"]
    assert "compact_headword_profile_menu.py:" in by_name["paddle_height_ratio"]["profile_reference_sites"]
    assert "0–1.25" in by_name["main_entry_x_ratio"]["center_display_unit"]
    assert "逐页版面适配" in by_name["ordinary_auto_columns"]["settings_center_path"]
    assert all(row["ui_contract_review"] == "manual_scope_precedence_and_runtime_review_required" for row in rows)
    assert "设置中心/REF/画框比例与图样匹配" in by_name["ref_match_threshold"]["settings_center_path"]
    assert "设置中心/高级/旧项目兼容" in by_name["ocr_engine"]["settings_center_path"]
    assert by_name["paddle_device"]["necessity_triage"] == "machine_local_replacement"
    assert by_name["separator_y_ink_safe_gap"]["necessity_triage"] == "compatibility_storage"
    assert "专家（折叠）" in by_name["separator_y_ink_safe_max_fraction"]["settings_center_path"]
    assert "OCR后端（折叠）" in by_name["tesseract_language"]["settings_center_path"]
    assert "解析正则（折叠）" in by_name["paddle_headword_regex"]["settings_center_path"]
    assert "缩图实验（折叠）" in by_name["layout_scale_enabled"]["settings_center_path"]
    assert "复合大字头专家（折叠）" in by_name["ordinary_compound_head_min_height_ratio"]["settings_center_path"]
    for key in ("illustration_detect_min_area_percent", "focused_review_page_range", "manual_columns", "paddle_band_width"):
        assert by_name[key]["necessity_triage"] == "compatibility_storage"
        assert not by_name[key]["settings_center_path"]
        assert by_name[key]["reviewed_ownership_note"]
    queue = json.loads((tmp_path / "parameter_necessity_review.json").read_text(encoding="utf-8"))
    assert {entry["name"] for entry in queue} == field_names
    assert sum(summary["necessity_review_counts"].values()) == len(field_names)
    for row in rows:
        if row["reviewed_owner_source"]:
            assert (ROOT / "src/picture_capture" / row["reviewed_owner_source"]).is_file()
    assert all(row["load_mechanism"] and row["gui_save_mechanism"] for row in rows)
    for row in rows:
        if row["name"] in names:
            assert "横线Y精修" in row["settings_center_path"]
            assert row["dedicated_help"] == "True"
            assert "refinement/separator_y.py" in row["runtime_static_read_sites"]
            assert row["runtime_status"] == "targeted_behavior_test"
            assert "test_ink_safe_separator_20261014.py" in row["targeted_algorithm_runtime_test"]
            assert "test_every_appsettings_value_roundtrips_through_json" in row["persistence_runtime_test"]
    review = json.loads(
        (tmp_path / "hardcoded_threshold_candidates.json").read_text(encoding="utf-8")
    )
    assert review and all(item["reviewed"] is False for item in review)
    assert any(item["kind"] == "numeric_keyword_default" for item in review)
    triage = json.loads(
        (tmp_path / "threshold_triage_summary.json").read_text(encoding="utf-8")
    )
    assert names <= set(triage["resolved_experimental_white_gap_thresholds"])


def test_invalid_typed_separator_values_rejected_before_gui_save():
    import pytest
    from picture_capture.ui.settings import lifecycle

    class Var:
        def __init__(self, value):
            self.value = value

        def get(self):
            return self.value

    for name, value in (
        ("separator_y_ink_safe_max_fraction", "NaN"),
        ("separator_y_ink_safe_ink_threshold", "256"),
        ("separator_y_ink_safe_ink_threshold", "2.5"),
        ("separator_y_ink_safe_existing_ink_ratio", "-1"),
        ("separator_y_ink_safe_gap_ink_ratio", "0.5"),
    ):
        with pytest.raises(ValueError):
            lifecycle.validate_separator_gap_controls({name: Var(value)})
    lifecycle.validate_separator_gap_controls({
        "separator_y_ink_safe_max_fraction": Var("0.25"),
        "separator_y_ink_safe_ink_threshold": Var("185"),
        "separator_y_ink_safe_existing_ink_ratio": Var("0.045"),
        "separator_y_ink_safe_gap_ink_ratio": Var("0.02"),
    })


def test_help_panel_has_real_scroll_region_and_live_wrapping():
    source = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    assert "_interactive_settings_panels.scrollable_settings_page(" in source
    panel = (ROOT / "src/picture_capture/ui/settings/interactive_panels.py").read_text(encoding="utf-8")
    assert "help_canvas = tk.Canvas(help_view" in panel
    assert 'orient="vertical", command=help_canvas.yview' in panel
    assert "scrollregion=cv.bbox(" in panel
    assert "textvariable=self._settings_help_body_var" in panel
    assert "help_canvas.yview_scroll(" in panel
    assert '("<MouseWheel>", "<Button-4>", "<Button-5>")' in panel


def test_audit_preserves_utf8_comparison_spans_and_setting_word_boundaries(tmp_path, monkeypatch):
    import ast
    import re

    spec = importlib.util.spec_from_file_location(
        "settings_runtime_audit", ROOT / "scripts" / "audit_settings_runtime.py"
    )
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    root = tmp_path / "source"
    package = root / "src" / "picture_capture"
    package.mkdir(parents=True)
    fixture = (
        'def check(settings, threshold=2, *, ratio=0.4):\n'
        '    if (settings.阈值 > 2 and getattr(settings, "ratio", 3) < 5):\n'
        '        settings.ratio = 0.3\n'
        '    if ("😀\u2028\x0c" == "x" and settings.threshold > 7):\n'
        '        pass\n'
        '    if (settings.threshold +\n'
        '        ' + ' ' * 250 + 'settings.ratio > 9):\n'
        '        pass\n'
    )
    path = package / "ocr_fixture.py"
    path.write_bytes(fixture.replace("\n", "\r\n").encode("utf-8"))
    (package / "invalid.py").write_text("def :", encoding="utf-8")
    monkeypatch.setattr(audit, "ROOT", root)
    monkeypatch.setattr(audit, "PACKAGE", package)
    fields = {"阈值", "threshold", "ratio"}
    refs, literals = audit.scan_reads_writes(fields)
    normalized = path.read_text(encoding="utf-8")
    relative = path.relative_to(root).as_posix()
    expected = []
    for node in ast.walk(ast.parse(normalized)):
        if isinstance(node, ast.Compare) and any(
            isinstance(n, ast.Constant) and type(n.value) in (int, float)
            and n.value not in (0, 1) for n in ast.walk(node)
        ):
            expression = ast.get_source_segment(normalized, node)
            expected.append({
                "file": relative, "line": node.lineno, "kind": "numeric_comparison",
                "expression": expression if len(expression) <= 230 else expression[:227] + "...",
            })
    assert expected and any(item["expression"].endswith("...") for item in expected)
    assert [item for item in literals if item["kind"] == "numeric_comparison"] == expected
    assert refs["阈值"]["reads"] == [f"{relative}:2"]
    assert refs["ratio"]["writes"] == [f"{relative}:3"]
    assert any(item["kind"] == "parse_error" for item in literals)
    assert {"numeric_function_default", "numeric_keyword_default"} <= {item["kind"] for item in literals}
    candidates = [{"expression": expr} for expr in (
        "thresholdish _threshold 阈值甲 ratio_2",
        "阈值 + ratio + threshold", "a-b a.b", "a\u0301b",
    )]
    keys = fields | {"a-b", "a.b", "a", "b"}
    expected_mentions = [
        sorted(key for key in keys if re.search(r"\b" + re.escape(key) + r"\b", item["expression"]))
        for item in candidates
    ]
    actual = list(audit.classified_candidates(candidates, keys))
    assert [item["existing_settings_mentioned"] for item in actual] == expected_mentions
    assert actual[0]["triage"] == "review_candidate_no_direct_settings"
    assert all(item["reviewed"] is False for item in actual)

def test_review_digit_map_partial_legacy_values_keep_original_key_positions():
    from picture_capture.ui.review_window_initialization import _review_digit_map_values

    defaults = list("áéíóúãçñõü")
    assert _review_digit_map_values([]) == defaults
    assert _review_digit_map_values(None) == defaults
    assert _review_digit_map_values("invalid legacy value") == defaults
    assert _review_digit_map_values(["A", ""]) == ["A", ""] + defaults[2:]
    assert _review_digit_map_values([""] * 10) == [""] * 10
    assert _review_digit_map_values(["x"] * 12) == ["x"] * 10

def test_indirect_settings_access_is_candidate_evidence_not_proven_read(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "settings_runtime_audit", ROOT / "scripts" / "audit_settings_runtime.py"
    )
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    package = tmp_path / "src" / "picture_capture"
    package.mkdir(parents=True)
    (package / "fixture.py").write_text(
        'def read(settings, workspace, name, payload):\n'
        '    getattr(settings, f"keyboard_scroll_{workspace}_mode", "both")\n'
        '    getattr(settings, name)\n'
        '    payload.get("manual_y")\n'
        '    settings["manual_y"] = 2\n'
        '    hasattr(settings, "manual_y")\n'
        '    getattr(settings, "manual_y")\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    monkeypatch.setattr(audit, "PACKAGE", package)
    fields = {"manual_y", "keyboard_scroll_main_mode", "keyboard_scroll_review_mode",
              "keyboard_scroll_units"}
    candidates = []
    refs, _ = audit.scan_reads_writes(fields, indirect_access=candidates)
    by_line = {row["line"]: row for row in candidates}
    assert by_line[2]["field_candidates"] == [
        "keyboard_scroll_main_mode", "keyboard_scroll_review_mode"]
    assert by_line[3]["resolution"] == "unresolved"
    assert by_line[3]["field_candidates"] == []
    assert all(by_line[i]["field_candidates"] == ["manual_y"] for i in (4, 5, 6))
    assert 7 not in by_line
    assert all(not row["reviewed"] for row in candidates)
    assert refs["manual_y"]["reads"] == ["src/picture_capture/fixture.py:7"]
    assert not refs["keyboard_scroll_main_mode"]["reads"]
