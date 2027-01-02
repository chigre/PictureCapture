"""Regression coverage for the supplemental Settings UI surface inventory."""
import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_settings_surface_inventory_covers_standard_custom_profile_and_quick_surfaces(tmp_path):
    script = ROOT / "scripts" / "audit_settings_surface.py"
    result = subprocess.run(
        [sys.executable, str(script), "--out", str(tmp_path)],
        capture_output=True, text=True, check=False, timeout=90,
    )
    assert result.returncode == 0, (
        f"settings surface audit failed (exit={result.returncode})\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    with (tmp_path / "settings_surface_inventory.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        rows = list(csv.DictReader(handle))
    with (tmp_path / "custom_control_inventory.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        custom = list(csv.DictReader(handle))
    summary = json.loads(
        (tmp_path / "settings_surface_summary.json").read_text(encoding="utf-8")
    )

    assert rows
    assert summary["appsettings_fields"] > 150
    assert all("decision_candidate" in row for row in rows)
    assert all("verification_evidence" in row for row in rows)
    assert all("range_review_status" in row for row in rows)
    assert all("help_review_status" in row for row in rows)
    assert all("help_source" in row for row in rows)
    assert all("compact_help_text" in row for row in rows)
    assert all("label_source" in row for row in rows)
    assert summary["surface_rows_without_literal_help"] >= 0
    assert summary["surface_rows_without_literal_spinner_range"] >= 0
    assert summary["surface_rows_with_unmapped_targeted_test"] >= 0
    assert summary["fields_with_shared_numeric_bounds"] > 0
    assert summary["quick_only_numeric_fields"] == 2
    assert summary["reviewed_numeric_fields"] > 0
    assert all("effective_numeric_bounds" in row for row in rows)
    assert all("settings_value_type" in row and "numeric_scalar" in row for row in rows)
    assert all("numeric_range_applicability" in row for row in rows)
    assert summary["numeric_appsettings_fields"] > 0
    assert summary["numeric_fields_with_explicit_range"] > 0
    assert summary["numeric_fields_without_explicit_range"] > 0
    assert summary["numeric_fields_not_direct_user_input"] > 0
    assert summary["numeric_fields_requiring_owner_review"] > 0
    assert (
        summary["numeric_fields_with_explicit_range"]
        + summary["numeric_fields_without_explicit_range"]
        == summary["numeric_appsettings_fields"]
    )
    assert summary["numeric_surface_rows_without_explicit_range"] > 0
    assert summary["surface_inventory_rows"] == len(rows)
    assert summary["custom_controls_including_machine_local_and_page_overrides"] == len(custom)
    assert summary["settings_precedence_layers"] >= 9
    with (tmp_path / "settings_precedence_matrix.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        precedence = list(csv.DictReader(handle))
    by_layer = {row["layer"]: row for row in precedence}
    assert "settings.json" in by_layer["Project AppSettings"]["storage"]
    assert "does not override" in by_layer["Project Profile sidecar"]["priority_or_precedence"]
    assert "persist=True" in by_layer["Main-window quick settings"]["rule"]
    assert "not one atomic transaction" in by_layer["Settings Center save"]["priority_or_precedence"]
    assert "profile-pair publication" in by_layer["Project Profile wizard"]["rule"]
    assert "machine, not project" in by_layer["Machine-local inference preferences"]["scope"]
    assert "overrides AppSettings.crop_parallel_workers" in by_layer["Project crop sidecar"]["priority_or_precedence"]
    assert "Per-image" in by_layer["Per-image PageSection boundaries"]["storage"]
    assert "does not mutate or persist" in by_layer["Ordinary auto-layout"]["rule"]
    assert "No active runtime precedence" in by_layer["Legacy crop special_pages map"]["priority_or_precedence"]

    def has(surface, field):
        return any(row["surface"] == surface and row["field"] == field for row in rows)

    assert has("Settings Center / standard schema", "ref_match_threshold")
    assert has("Settings Center / custom control", "paddle_device")
    assert not has("Settings Center / custom control", "crop_parallel_workers")
    assert has("Main window", "main_entry_font_size")
    assert has("Main window", "hide_overlays")
    profile_header_label = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "profile_header_percent"
    )
    assert profile_header_label["label"] == "排除高度%"
    assert profile_header_label["label_source"] == "Compact menu definition"
    profile_side_label = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "profile_side_percent_a"
    )
    assert profile_side_label["label"] == "A页排除宽度%"
    assert profile_side_label["label_source"] == "Compact menu definition"
    first_page_label = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "profile_first_page_variant"
    )
    assert first_page_label["label"] == "A/B起始页"
    assert first_page_label["label_source"] == "Compact menu definition"
    compact_display_label = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "right_ratio"
    )
    assert compact_display_label["label"] == "横线显示长度%"
    assert compact_display_label["label_source"] == "Compact menu definition"
    display_color = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "guide_color"
    )
    assert display_color["settings_value_type"] == "str"
    assert display_color["numeric_scalar"] == "False"
    assert display_color["numeric_range_applicability"].startswith("Not applicable")
    integer_geometry = next(
        row for row in rows
        if row["surface"] == "Settings Center / standard schema" and row["field"] == "manual_x"
    )
    assert integer_geometry["settings_value_type"] == "int"
    assert integer_geometry["numeric_scalar"] == "True"
    assert "Explicit Settings Center spinner" in integer_geometry["numeric_range_applicability"]
    quick_columns = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "columns"
    )
    assert quick_columns["control_kind"] == "typed quick field (int)"
    assert quick_columns["settings_value_type"] == "int"
    assert quick_columns["numeric_scalar"] == "True"
    assert "REVIEWED_INPUT_BOUNDS=(1, 12, True)" == quick_columns["effective_numeric_bounds"]
    quick_section_width = next(row for row in rows if row["field"] == "page_section_width")
    assert quick_section_width["effective_numeric_bounds"] == "QUICK_ONLY_INPUT_BOUNDS=(1, 20, True)"
    assert "QUICK_ONLY_INPUT_BOUNDS" in quick_section_width["range_review_status"]
    crop_preview_font = next(row for row in rows if row["field"] == "crop_preview_font_size")
    assert crop_preview_font["effective_numeric_bounds"] == "QUICK_ONLY_INPUT_BOUNDS=(5, 200, True)"
    assert has("Project Profile", "profile_header_percent")
    profile_header = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "profile_header_percent"
    )
    assert profile_header["settings_value_type"] == "float"
    assert profile_header["numeric_scalar"] == "True"
    assert profile_header["help_source"] == "Compact menu tooltip"
    assert "有页眉，排除固定区域" in profile_header["help_text"]
    profile_side = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "profile_side_percent_a"
    )
    assert profile_side["help_source"] == "Compact menu tooltip"
    assert "A/B 页外侧交替" in profile_side["help_text"]
    auto_layout = next(
        row for row in rows
        if row["surface"] == "Main window" and row["field"] == "ordinary_auto_layout"
    )
    assert "不写回项目基准" in auto_layout["compact_help_text"]

    device = next(row for row in rows if row["surface"] == "Settings Center / custom control"
                  and row["field"] == "paddle_device")
    assert "Machine-local" in device["scope_candidate"]
    assert "runtime_environment" in device["persistence_owner"]
    assert "machine-local" in device["decision_candidate"]

    crop_fields = {row["field"] for row in custom}
    parallel = next(row for row in custom if row["field"] == "parallel_workers")
    assert parallel["surface"] == "Settings Center / crop"
    assert "0–8" in parallel["valid_range_or_rule"]
    assert parallel["help_text"]
    assert {
        "general_top_y", "general_bottom_y", "parallel_workers",
        "entry_width_mode", "single_line_crop_merge_by_page",
        "unlined_export_filter_enabled", "unlined_export_filter_blank",
        "unlined_export_left_white_percent", "special_pages",
        "PageSection.boundaries", "unlined_export_blank_ink_percent", "paddle_device",
        "paddle_mkldnn", "paddle_cpu_workers",
    } <= crop_fields
    section = next(row for row in custom if row["field"] == "PageSection.boundaries")
    assert section["surface"] == "Main window / page list Section"
    assert "page_sections_path_for_image" in section["persistence_owner"]
    assert "0–10" in section["valid_range_or_rule"]
    special = next(row for row in custom if row["field"] == "special_pages")
    assert special["surface"] == "Legacy storage / not a visible control"
    assert "not the page-list Section editor" in special["dependency"]
    legacy = next(row for row in custom if row["field"] == "unlined_export_blank_ink_percent")
    assert legacy["surface"] == "Legacy storage / not a visible control"
    assert "removes this obsolete key" in legacy["dependency"] or "removes it on save" in legacy["dependency"] or "removes" in legacy["dependency"]
    assert all("decision_candidate" in row for row in custom)
    assert all("verification_evidence" in row for row in custom)
    legacy_key = next(row for row in custom if row["field"] == "unlined_export_blank_ink_percent")
    assert "Deprecate as an active control" in legacy_key["decision_candidate"]
    section_decision = next(row for row in custom if row["field"] == "PageSection.boundaries")
    assert "per-image geometry" in section_decision["decision_candidate"]
    workers = next(row for row in custom if row["field"] == "parallel_workers")
    assert "0–8" in workers["valid_range_or_rule"]
    assert "AppSettings.crop_parallel_workers" in workers["dependency"]
    machine = next(row for row in custom if row["field"] == "paddle_cpu_workers")
    assert "os.cpu_count()" in machine["valid_range_or_rule"]
    assert "newly created OCR/TextDetection engines" in machine["application_timing"]
