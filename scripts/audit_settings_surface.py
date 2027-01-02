"""Supplemental Settings Center / Profile / main-window surface inventory.

This static AST audit complements audit_settings_runtime.py. It records
entrypoint evidence and the separate custom crop / machine-local settings
owners. It does not claim that a source reference proves a live widget or
resolves every dynamic precedence path.
"""
from __future__ import annotations

import argparse
import ast
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "picture_capture"
sys.path.insert(0, str(ROOT / "scripts"))
import audit_settings_runtime as base  # noqa: E402


def _assignments(tree: ast.Module) -> dict[str, ast.AST]:
    found: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id] = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            found[node.target.id] = node.value
    return found


def _literal_constants(path: Path) -> dict[str, object]:
    values: dict[str, object] = {}
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for name, node in _assignments(tree).items():
        try:
            values[name] = ast.literal_eval(node)
        except (ValueError, TypeError):
            continue
    return values


def _compact_label_metadata(fields: set[str]) -> dict[str, str]:
    """Extract literal labels from compact menu tuples and field-builder calls."""
    result: dict[str, str] = {}
    tuple_specs = {
        "LAYOUT_ROWS": (0, 1),
        "PROFILE_TEXT_FIELDS": (0, 1),
        "PROFILE_TEMPLATE_FIELDS": (0, 1),
        "PROFILE_PERCENT_FIELDS": (0, 1),
        "HEADWORD_CHECKS": (0, 1),
        "TAIL_CHECKS": (0, 1),
        "SYMBOL_CHECKS": (0, 1),
        "CJK_CHECKS": (0, 1),
        "NUMBER_FIELDS": (1, 0),
    }
    for path in sorted((PACKAGE / "ui").glob("compact*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assignments = _assignments(tree)
        for constant_name, (label_index, field_index) in tuple_specs.items():
            node = assignments.get(constant_name)
            if not isinstance(node, (ast.Tuple, ast.List)):
                continue
            for item in node.elts:
                if not isinstance(item, (ast.Tuple, ast.List)):
                    continue
                if len(item.elts) <= max(label_index, field_index):
                    continue
                label_node = item.elts[label_index]
                field_node = item.elts[field_index]
                if (
                    isinstance(label_node, ast.Constant) and isinstance(label_node.value, str)
                    and isinstance(field_node, ast.Constant) and isinstance(field_node.value, str)
                    and field_node.value in fields
                ):
                    result[field_node.value] = label_node.value.rstrip(":：")

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function_name = (
                node.func.id if isinstance(node.func, ast.Name) else
                node.func.attr if isinstance(node.func, ast.Attribute) else ""
            )
            if function_name == "value" and len(node.args) >= 3:
                label_node, field_node = node.args[1], node.args[2]
                if (
                    isinstance(label_node, ast.Constant) and isinstance(label_node.value, str)
                    and isinstance(field_node, ast.Constant) and isinstance(field_node.value, str)
                    and field_node.value in fields
                ):
                    result[field_node.value] = label_node.value.rstrip(":：")
            elif function_name in {"check", "_check"} and len(node.args) >= 3:
                label_node, variable_node = node.args[1], node.args[2]
                field = None
                if isinstance(variable_node, ast.Subscript):
                    key_node = variable_node.slice
                    if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
                        field = key_node.value
                elif isinstance(variable_node, ast.Attribute) and variable_node.attr == "hide_var":
                    field = "hide_overlays"
                if (
                    isinstance(label_node, ast.Constant) and isinstance(label_node.value, str)
                    and field in fields
                ):
                    result[field] = label_node.value
            elif function_name == "choice" and len(node.args) >= 2:
                field_node, label_node = node.args[0], node.args[1]
                if (
                    isinstance(field_node, ast.Constant) and isinstance(field_node.value, str)
                    and isinstance(label_node, ast.Constant) and isinstance(label_node.value, str)
                    and field_node.value in fields
                ):
                    result[field_node.value] = label_node.value
            elif function_name == "font_style" and len(node.args) >= 4:
                names = [
                    arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None
                    for arg in node.args[1:4]
                ]
                for field, label in zip(names, ("字体大小", "粗体", "斜体")):
                    if field in fields:
                        result[field] = label
            elif function_name == "family_line" and node.args:
                field_node = node.args[0]
                if (
                    isinstance(field_node, ast.Constant)
                    and isinstance(field_node.value, str)
                    and field_node.value in fields
                ):
                    result[field_node.value] = "字体"
    return result


def _compact_help_metadata(fields: set[str]) -> dict[str, str]:
    """Collect literal field help shared by compact UI and inventory."""
    result: dict[str, str] = {}
    for path in sorted((PACKAGE / "ui").glob("compact*.py")):
        values = _literal_constants(path)
        mapping = values.get("COMPACT_FIELD_HELP")
        if isinstance(mapping, dict):
            for name, help_text in mapping.items():
                if name in fields and isinstance(help_text, str):
                    result[name] = help_text
    return result


def _numeric_scalar_annotation(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id in {"int", "float"}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _numeric_scalar_annotation(node.left) or _numeric_scalar_annotation(node.right)
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        if node.value.id == "Optional":
            return _numeric_scalar_annotation(node.slice)
        if node.value.id == "Union" and isinstance(node.slice, ast.Tuple):
            return any(_numeric_scalar_annotation(item) for item in node.slice.elts)
    return False


def _appsettings_value_types(fields: set[str]) -> dict[str, tuple[str, bool]]:
    """Read AppSettings scalar annotations without importing the application."""
    path = PACKAGE / "profile" / "settings_model.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    model = next(
        (node for node in tree.body
         if isinstance(node, ast.ClassDef) and node.name == "AppSettings"),
        None,
    )
    if model is None:
        return {}
    result: dict[str, tuple[str, bool]] = {}
    for node in model.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id in fields
        ):
            result[node.target.id] = (
                ast.unparse(node.annotation),
                _numeric_scalar_annotation(node.annotation),
            )
    return result


def _numeric_contract_bounds(fields: set[str]) -> dict[str, str]:
    """Read the effective shared validation maps without importing app code."""
    path = PACKAGE / "profile" / "ocr_parameter_contract.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assignments = _assignments(tree)
    result: dict[str, str] = {}
    for mapping_name in ("REVIEWED_INPUT_BOUNDS", "QUICK_ONLY_INPUT_BOUNDS"):
        node = assignments.get(mapping_name)
        if node is None:
            continue
        try:
            values = ast.literal_eval(node)
        except (ValueError, TypeError):
            continue
        if not isinstance(values, dict):
            continue
        for field, bounds in values.items():
            if field in fields:
                result[field] = f"{mapping_name}={bounds!r}"
    return result


def _quick_control_types(fields: set[str]) -> dict[str, str]:
    path = PACKAGE / "ui" / "quick_state.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    result: dict[str, str] = {}
    for name, node in _assignments(tree).items():
        if name == "QUICK_FIELD_TYPES" and isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    kind = value.id if isinstance(value, ast.Name) else "unknown"
                    if key.value in fields:
                        result[key.value] = "typed quick field (" + kind + ")"
        elif name in {"QUICK_BOOLEAN_FIELDS", "QUICK_COLOR_FIELDS"} and isinstance(node, (ast.Tuple, ast.List)):
            kind = "quick toggle" if name == "QUICK_BOOLEAN_FIELDS" else "quick color control"
            for item in node.elts:
                if isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value in fields:
                    result[item.value] = kind

    # These controls are created outside QUICK_FIELD_TYPES but have explicit
    # main-window widgets and a dedicated apply/persistence route.
    extras = {
        "paddle_lens_mode": "quick choice (Lens mode)",
        "paddle_preprocessing": "dynamic quick choice (OCR preprocessing)",
        "hide_overlays": "main-window display toggle",
        "polygon_mode": "main-window illustration display toggle",
    }
    for name, kind in extras.items():
        if name in fields:
            result[name] = kind
    return result


def _surface_references(fields: set[str]) -> dict[str, dict[str, list[str]]]:
    ui = PACKAGE / "ui"
    profile = PACKAGE / "profile"
    surfaces = {
        "main_window": (
            sorted(ui.glob("compact*.py"))
            + sorted(ui.glob("quick_*.py"))
        ),
        "profile": (
            sorted(profile.glob("wizard_*.py"))
            + [profile / name for name in (
                "parameter_help_ui.py", "ordinary_evidence_ui.py", "indent_ui.py",
            )]
            + [ui / name for name in (
                "compact_layout_profile_menu.py", "compact_headword_profile_menu.py",
                "compact_ordinary_evidence_menu.py",
            )]
        ),
        "settings_center_custom": [
            ui / "settings" / name for name in (
                "dialog_initialization.py", "crop.py", "inference_performance.py",
                "ref_box.py", "illustration.py",
            )
        ],
    }
    result = {name: {surface: [] for surface in surfaces} for name in fields}
    for surface, paths in surfaces.items():
        unique_paths = sorted({path for path in paths if path.is_file()})
        for path in unique_paths:
            relative = path.relative_to(PACKAGE).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                field_name = (
                    node.attr if isinstance(node, ast.Attribute) else
                    node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else
                    None
                )
                if field_name in fields:
                    result[field_name][surface].append(f"{relative}:{node.lineno}")
    return result


def _scope_note(name: str, triage: str, reviewed_note: str) -> str:
    if triage == "machine_local_replacement":
        return "Machine-local runtime preference; AppSettings copy is compatibility storage only."
    if triage == "metadata_only":
        return "Project/Profile metadata; not an OCR or layout decision threshold."
    if triage == "migration_only":
        return "Migration/version marker; not a routine processing control."
    if triage == "display_only":
        return "Display preference; does not directly alter stored OCR/crop geometry."
    if triage == "compatibility_storage":
        return "Legacy/compatibility storage; current user-facing behavior may be elsewhere."
    if reviewed_note:
        return reviewed_note
    return "AppSettings field; project/user/Profile/page scope and precedence require field-specific review."


def _decision_candidate(surface: str, name: str, triage: str) -> str:
    if triage == "machine_local_replacement":
        return "Retain as machine-local; keep AppSettings compatibility copy non-authoritative."
    if triage == "metadata_only":
        return "Retain as project metadata; do not treat as an algorithm tuning control."
    if triage == "migration_only":
        return "Retain for migration/compatibility; do not expose as a routine user control."
    if triage == "display_only":
        return "Retain as display-only; keep separate from output geometry."
    if triage == "compatibility_storage":
        return "Retain for compatibility; verify current reader/writer before changing or removing."
    if triage == "unproven_runtime_consumer":
        return "Retain until dynamic consumers and legacy compatibility are checked; static absence is not deprecation evidence."
    if triage == "diagnostic_only":
        return "Retain under advanced/diagnostic workflow; do not present as an algorithm-quality threshold."
    if triage == "experimental_runtime_control":
        return "Retain as opt-in experimental control; keep default-off semantics and disclose prerequisites."
    if triage == "workflow_control":
        return "Retain as a workflow control; clarify its task and activation conditions."
    if triage == "operational_control":
        return "Retain as an operational control; explain timing and persistence."
    if triage == "branch_specific_control":
        return "Retain as branch-specific control; explain which action path consumes it."
    if surface == "Main window":
        return "Retain as task-context control; merge/remove duplicates only after equivalence is proven."
    if surface == "Project Profile":
        return "Retain as a Profile rule; verify preset seeding and project override behavior."
    if surface == "Settings Center / custom control":
        return "Retain pending custom-owner save/reopen and processing verification."
    return "Retain pending field-specific validation, save/reopen and precedence evidence; no deletion/merge from AST alone."


def _persistence_note(surface: str, name: str, triage: str) -> str:
    if triage == "machine_local_replacement":
        return "runtime_environment via save_runtime_setting; machine-local, not project settings."
    if surface == "Settings Center / standard schema":
        return ("SettingsDialog.save in ui/settings/field_form_runtime.py; with an open project "
                "writes project settings and Project Profile. No-project behavior is separate.")
    if surface == "Settings Center / custom control":
        if name == "crop_parallel_workers":
            return ("Custom crop editor: project _CropSettings.json parallel_workers overrides "
                    "AppSettings.crop_parallel_workers; no-project mode mutates that field in memory only.")
        return "Dedicated custom panel owner; inspect the cited save/load function, not the generic field form."
    if surface == "Main window":
        return ("Compact task/display controls update the active AppSettings through quick apply; "
                "explicit persist and debounced autosave routes must be traced separately.")
    if surface == "Project Profile":
        return ("Profile wizard assembles an AppSettings candidate and uses wizard persistence; "
                "preset seeding and project/page overrides need field-specific precedence review.")
    return "No persistence owner established by this static entrypoint evidence."


def build_surface_rows(fields: dict[str, str]) -> list[dict[str, str]]:
    names = set(fields)
    groups = base.schema_locations(names)
    ui_refs = _surface_references(names)
    metadata = base.literal_schema_metadata()
    quick_types = _quick_control_types(names)
    numeric_contracts = _numeric_contract_bounds(names)
    value_types = _appsettings_value_types(names)
    compact_help = _compact_help_metadata(names)
    compact_labels = _compact_label_metadata(names)
    rows: list[dict[str, str]] = []

    for name, default in fields.items():
        refs = ui_refs[name]
        reviewed = base.REVIEWED_OWNERS.get(name)
        triage = reviewed[0] if reviewed else "manual_review_required"
        reviewed_note = reviewed[1] if reviewed else ""
        center_path, _status = base.user_ui_path(groups.get(name, ()), name)
        center_custom = refs["settings_center_custom"]
        main_refs = refs["main_window"]
        profile_refs = refs["profile"]
        schema_label = metadata.get("SETTING_LABELS", {}).get(name, "")
        compact_label = compact_labels.get(name, "")
        label = schema_label or compact_label
        label_source = (
            "Settings Center schema" if schema_label else
            "Compact menu definition" if compact_label else ""
        )
        schema_help_text = metadata.get("SETTING_HELP", {}).get(
            name, metadata.get("CHECK_HELP", {}).get(name, "")
        )
        compact_help_text = compact_help.get(name, "")
        help_text = schema_help_text or compact_help_text
        help_source = (
            "Settings Center schema" if schema_help_text else
            "Compact menu tooltip" if compact_help_text else ""
        )
        unit = metadata.get("SETTING_UNITS", {}).get(name, "")
        bounds = metadata.get("SETTING_SPIN", {}).get(name, "")
        numeric_contract = numeric_contracts.get(name, "")
        settings_value_type, numeric_scalar = value_types.get(name, ("unknown", False))

        def add(surface: str, kind: str, location: str, evidence: list[str]) -> None:
            rows.append({
                "field": name,
                "surface": surface,
                "entrypoint_kind": kind,
                "ui_location": location,
                "control_kind": quick_types.get(name, kind),
                "default_expression": default or "",
                "label": label,
                "label_source": label_source,
                "unit": unit,
                "spinner_bounds_step": str(bounds),
                "settings_value_type": settings_value_type,
                "numeric_scalar": numeric_scalar,
                "effective_numeric_bounds": numeric_contract,
                "help_text": str(help_text),
                "help_source": help_source,
                "compact_help_text": compact_help_text,
                "scope_candidate": _scope_note(name, triage, reviewed_note),
                "dependencies_and_runtime_note": reviewed_note,
                "numeric_range_applicability": (
                    "Not applicable: non-numeric AppSettings field."
                    if not numeric_scalar else
                    "Not a direct user input; compatibility, metadata, migration or derived storage."
                    if triage in {"compatibility_storage", "metadata_only", "migration_only", "derived_readonly", "workflow_control", "versioned_policy"} else
                    "Explicit spinner and shared numeric validator."
                    if bounds and numeric_contract else
                    "Explicit Settings Center spinner; native validator owner still requires verification."
                    if bounds else
                    f"Shared numeric validator found: {numeric_contract}; no Settings Center spinner."
                    if numeric_contract else
                    "Numeric scalar without a literal spinner/shared bound; inspect dynamic or image-dependent validation."
                ),
                "range_review_status": (
                    "Not applicable: non-numeric AppSettings field."
                    if not numeric_scalar else
                    f"Settings Center spinner range {bounds}; shared validation {numeric_contract}."
                    if bounds and numeric_contract else
                    "Settings Center spinner range found; native validation owner still requires verification."
                    if bounds else
                    f"Shared numeric validation contract found ({numeric_contract}); no Settings Center spinner range."
                    if numeric_contract else
                    "Numeric scalar has no literal spinner/shared bound; review dynamic, image-dependent or owner-specific validation before adding a fixed limit."
                ),
                "help_review_status": (
                    f"Dedicated literal help text found ({help_source})."
                    if help_text else
                    "No dedicated literal Settings Center help entry found in the static schema."
                ),
                "decision_candidate": _decision_candidate(surface, name, triage),
                "verification_evidence": (
                    base.TARGETED_RUNTIME_TESTS.get(name, "")
                    or "No field-specific runtime test mapped by the audit; manual verification required."
                ),
                "persistence_owner": _persistence_note(surface, name, triage),
                "effective_precedence": "Not inferred from AST; manually trace Settings/Profile/page overrides.",
                "application_timing": (
                    "On Settings Center save; custom controls may publish separate files."
                    if surface.startswith("Settings Center") else
                    "On quick apply/redraw; disk persistence depends on persist/autosave route."
                    if surface == "Main window" else
                    "When the Profile wizard applies/completes; verify seed and override semantics."
                ),
                "static_evidence_sites": ";".join(sorted(set(evidence))),
                "runtime_test": base.TARGETED_RUNTIME_TESTS.get(name, ""),
                "triage": triage,
                "review_status": "Static entrypoint evidence only; retain pending manual behavior/precedence review.",
            })

        if groups.get(name):
            add(
                "Settings Center / standard schema",
                "schema field/check group",
                center_path or ";".join(groups[name]),
                [f"ui/settings/schema.py:{group}" for group in groups[name]],
            )
        # crop_parallel_workers is only the no-project fallback in AppSettings.
        # The visible project control is the separate crop-sidecar key
        # "parallel_workers", inventoried in custom_control_inventory.csv.
        if name != "crop_parallel_workers" and (
            center_custom or (name in base.CUSTOM_CENTER_PATHS and not groups.get(name))
        ):
            add(
                "Settings Center / custom control",
                "custom panel / runtime setting reference",
                base.CUSTOM_CENTER_PATHS.get(name, "Custom panel; inspect evidence sites"),
                center_custom or [base.CUSTOM_CENTER_PATHS.get(name, "custom control")],
            )
        if main_refs:
            add(
                "Main window",
                "compact task/display/context control reference",
                "Main window / compact task, display and layout menus",
                main_refs,
            )
        if profile_refs:
            add(
                "Project Profile",
                "wizard / Profile assembly reference",
                "Project Profile wizard and Profile-specific menus",
                profile_refs,
            )
    return rows


def _crop_defaults(tree: ast.Module) -> dict[str, str]:
    result: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name != "build_crop_settings_tab":
            continue
        for child in ast.walk(node):
            if not isinstance(child, ast.Assign):
                continue
            if not any(isinstance(target, ast.Name) and target.id == "defaults" for target in child.targets):
                continue
            if isinstance(child.value, ast.Dict):
                for key, value in zip(child.value.keys, child.value.values):
                    if isinstance(key, ast.Constant) and isinstance(key.value, str):
                        result[key.value] = ast.unparse(value)
    return result


def build_custom_control_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    crop_ui_path = PACKAGE / "ui" / "settings" / "crop.py"
    crop_settings_path = PACKAGE / "crop" / "settings.py"
    crop_tree = ast.parse(crop_ui_path.read_text(encoding="utf-8"))
    crop_constants = _assignments(crop_tree)
    help_map = ast.literal_eval(crop_constants["CROP_CONTROL_HELP"])
    defaults = _crop_defaults(crop_tree)
    storage = _literal_constants(crop_settings_path)
    crop_validation = {
        "general_top_y": "Nonnegative integer; original-image Y; used only for Section=0 pages.",
        "general_bottom_y": "Nonnegative integer; 0 means page bottom; otherwise must exceed general_top_y.",
        "entry_left_padding_x": "Nonnegative integer; original-image pixels.",
        "entry_right_padding_x": "Nonnegative integer; original-image pixels.",
        "integrate_illustrations": "Boolean; only affects PPP participation in entry crop bounds/order.",
        "polygon_margin": "Nonnegative integer; original-image pixels around PPP polygon ROI.",
        "parallel_workers": "Integer 0–8; 0=auto, 1=serial; project sidecar overrides AppSettings default.",
        "entry_width_mode": "Enum: off / auto / fixed.",
        "entry_fixed_width": "Nonnegative integer; must be >=1 when entry_width_mode=fixed.",
        "illustration_pad_to_entry_width": "Boolean; pad narrower illustration PNGs, never shrink wider output.",
        "entry_transparent_background": "Boolean; pure-white entry PNG background to transparency.",
        "illustration_transparent_background": "Boolean; polygon exterior and pure-white pixels to transparency.",
    }
    crop_units = {
        "general_top_y": "original-image px (Y)",
        "general_bottom_y": "original-image px (Y)",
        "entry_left_padding_x": "original-image px (X)",
        "entry_right_padding_x": "original-image px (X)",
        "polygon_margin": "original-image px",
        "parallel_workers": "processes",
        "entry_fixed_width": "export PNG px",
    }
    for name, pair in help_map.items():
        label, help_text = pair
        rows.append({
            "field": name,
            "surface": "Settings Center / crop",
            "control_kind": (
                "choice" if name == "entry_width_mode" else
                "toggle" if isinstance(defaults.get(name, ""), str) and defaults.get(name, "").startswith("bool(") else
                "text/integer input"
            ),
            "label": label,
            "default_expression": defaults.get(name, ""),
            "unit": crop_units.get(name, "boolean / choice"),
            "valid_range_or_rule": crop_validation.get(name, "See native crop_settings_payload validation."),
            "dependency": (
                "Section>0 pages use page-level Section boundaries instead of the generic top/bottom values."
                if name in {"general_top_y", "general_bottom_y"} else
                "Applies only when the corresponding width mode is selected."
                if name == "entry_fixed_width" else
                "Uses AppSettings.crop_parallel_workers as fallback; project sidecar value wins."
                if name == "parallel_workers" else
                "See help text."
            ),
            "help_text": help_text,
            "scope": "Project crop sidecar (_CropSettings.json); no-project mode copies only parallel_workers into in-memory AppSettings.",
            "persistence_owner": "ui/settings/crop.py::save_integrated_crop_settings -> _CropSettings.json when a project is open; no-project mode only mutates AppSettings.crop_parallel_workers in memory.",
            "application_timing": "Subsequent crop/export operation; not OCR recognition or Layout analysis.",
            "static_evidence_sites": "ui/settings/crop.py; crop/settings.py",
            "review_status": "Source-reviewed custom control; Tk save/reopen and real export parity still required.",
        })

    merge_tree = ast.parse((PACKAGE / "crop" / "single_line_merge_settings.py").read_text(encoding="utf-8"))
    merge = _literal_constants(PACKAGE / "crop" / "single_line_merge_settings.py")
    filter_tree = ast.parse((PACKAGE / "crop" / "unlined_export_filter_settings.py").read_text(encoding="utf-8"))
    filter_values = _literal_constants(PACKAGE / "crop" / "unlined_export_filter_settings.py")
    merge_key = storage["SINGLE_LINE_MERGE_KEY"]
    filter_enabled_key = storage["UNLINED_FILTER_ENABLED_KEY"]
    filter_blank_key = storage["UNLINED_FILTER_BLANK_KEY"]
    left_white_key = storage["UNLINED_LEFT_WHITE_PERCENT_KEY"]
    extra = [
        (merge_key, merge["MERGE_LABEL"], False, "boolean", "Boolean; enabled merges valid per-page single-line PNG slices in reading order.", merge["MERGE_HELP"], "load_merge_by_page/save_merge_by_page; project _CropSettings.json."),
        (filter_enabled_key, filter_values["FILTER_LABEL"], False, "boolean", "Boolean master switch; only applies to Layout-restored rows with no PDIC line.", filter_values["FILTER_HELP"], "load_unlined_filter_settings/save_unlined_filter_settings; project _CropSettings.json."),
        (filter_blank_key, filter_values["BLANK_LABEL"], False, "boolean", "Boolean child switch; requires filter master to be enabled.", filter_values["BLANK_HELP"], "load_unlined_filter_settings/save_unlined_filter_settings; project _CropSettings.json."),
        (left_white_key, "左侧连续白色宽度阈值", 50.0, "%", "Number 0–100%; strict greater-than threshold on the continuous blank run from the slice's left edge.", filter_values["THRESHOLD_HELP"], "load_unlined_filter_settings/save_unlined_filter_settings; project _CropSettings.json."),
    ]
    for name, label, default, unit, rule, help_text, owner in extra:
        rows.append({
            "field": name, "surface": "Settings Center / crop",
            "control_kind": "toggle" if unit == "boolean" else "numeric input",
            "label": label, "default_expression": repr(default), "unit": unit,
            "valid_range_or_rule": rule,
            "dependency": "Created only when a project root is available; the filter child/threshold are disabled unless their parent options are active.",
            "help_text": help_text,
            "scope": "Project-specific _CropSettings.json sidecar.",
            "persistence_owner": owner,
            "application_timing": "Subsequent single-line crop or unlined-row export, as applicable.",
            "static_evidence_sites": "ui/settings/crop.py; crop/single_line_merge_settings.py; crop/unlined_export_filter_settings.py",
            "review_status": "Source-reviewed custom control; Tk save/reopen and real export parity still required.",
        })

    obsolete_key = storage["UNLINED_BLANK_INK_PERCENT_KEY"]
    rows.append({
        "field": obsolete_key, "surface": "Legacy storage / not a visible control",
        "control_kind": "deprecated compatibility key", "label": "旧整体墨迹占比阈值（已弃用）",
        "default_expression": str(storage["DEFAULT_UNLINED_BLANK_INK_PERCENT"]),
        "unit": "%", "valid_range_or_rule": "Legacy 0–10%; no longer used by the current filter.",
        "dependency": "The current filter uses continuous left-white width; save_unlined_filter_settings removes this obsolete key.",
        "help_text": "Not exposed as a current user control.",
        "scope": "Legacy project sidecar compatibility only.",
        "persistence_owner": "crop/unlined_export_filter_settings.py removes this key on save.",
        "application_timing": "No current runtime effect.",
        "static_evidence_sites": "crop/settings.py; crop/unlined_export_filter_settings.py",
        "review_status": "Keep as compatibility evidence; do not expose or migrate its numeric value.",
    })
    rows.append({
        "field": "special_pages", "surface": "Legacy storage / not a visible control",
        "control_kind": "legacy crop compatibility map",
        "label": "旧版特殊页面切图映射（当前无独立控件）",
        "default_expression": "{}",
        "unit": "legacy per-page source-pixel bounds",
        "valid_range_or_rule": "The loader normalizes nonnegative top_y/bottom_y pairs; static repository search found no current runtime consumer beyond load/preserve/write.",
        "dependency": "Retained in _CropSettings.json for compatibility; it is not the page-list Section editor.",
        "help_text": "Not exposed as a current user control. Do not delete or migrate without a separate compatibility review.",
        "scope": "Legacy project crop sidecar compatibility only.",
        "persistence_owner": "crop/settings.py normalization and ui/settings/crop.py payload preserve the map; no active writer/reader workflow found.",
        "application_timing": "No current runtime effect established.",
        "static_evidence_sites": "crop/settings.py; ui/settings/crop.py",
        "review_status": "Static evidence indicates a retained legacy key; confirm historical project compatibility before removal.",
    })
    rows.append({
        "field": "PageSection.boundaries", "surface": "Main window / page list Section",
        "control_kind": "per-page section count and drag-boundary editor",
        "label": "页面列表 Section 数量 / 上下边界",
        "default_expression": "[] (Section=0)",
        "unit": "source-image X/Y segments; runtime uses canonical vertical coordinates",
        "valid_range_or_rule": "Section count 0–10; boundaries must have positive height and cannot overlap. If count is unchanged, existing boundaries are preserved; changing count derives equal intervals from effective page geometry.",
        "dependency": "Initial boundaries use effective_page_settings and derive_geometry; Section=0 means the whole page.",
        "help_text": "Double-click the page-list Section cell; choose 0–10. For Section>0, drag dashed boundaries and double-click to confirm.",
        "scope": "Per-image sidecar; affects only the selected page.",
        "persistence_owner": "persistence/page_sections.py::write_page_sections -> page_sections_path_for_image; atomic replace and byte verification.",
        "application_timing": "Current page reading lanes, ordering and page-specific geometry/crop operations.",
        "static_evidence_sites": "ui/page_index_workflow.py; ui/section_draft.py; persistence/page_sections.py",
        "review_status": "Source-reviewed per-page owner; cross-platform Tk drag/confirm and save/reopen parity remain acceptance tests.",
    })

    perf_path = PACKAGE / "ui" / "settings" / "inference_performance.py"
    perf_tree = ast.parse(perf_path.read_text(encoding="utf-8"))
    perf_constants = _literal_constants(perf_path)
    perf_options = {
        "paddle_device": ( "推理设备", "radio", "auto", tuple(label for value, label in perf_constants["DRAW_DEVICE_OPTIONS"]), "auto / cpu / gpu", "Machine-local runtime device selection; Paddle disabled means no device probe."),
        "paddle_mkldnn": ("MKL-DNN（oneDNN）CPU 加速", "radio", "auto", tuple(label for value, label in perf_constants["MKLDNN_OPTIONS"]), "auto / on / off", "Auto attempts oneDNN and falls back on initialization incompatibility."),
        "paddle_cpu_workers": ("CPU 页面并行进程数", "combobox", "auto", (), "auto or integer 1..os.cpu_count()", "Used by CPU-only ordinary-line experiment and multi-page refine; high values increase model memory pressure."),
    }
    for name, (label, control_kind, default, choices, rule, dependency) in perf_options.items():
        rows.append({
            "field": name, "surface": "Settings Center / machine-local performance",
            "control_kind": control_kind, "label": label,
            "default_expression": f'runtime_setting("{name}", "{default}")',
            "unit": "none" if name != "paddle_cpu_workers" else "processes",
            "valid_range_or_rule": rule, "dependency": dependency,
            "help_text": "Only current-computer settings; not transferred with dictionary projects. Changes affect newly created OCR/TextDetection engines.",
            "scope": "Machine-local runtime_environment; not project AppSettings.",
            "persistence_owner": "ui/settings/inference_performance.py::save_local -> save_runtime_setting; clears OCR/TextDetection caches.",
            "application_timing": "After save, newly created OCR/TextDetection engines use the new configuration.",
            "static_evidence_sites": "ui/settings/inference_performance.py; runtime/environment.py",
            "review_status": "Source-reviewed machine-local control; verify engine recreation behavior on each platform.",
        })

    for row in rows:
        name = row["field"]
        surface = row["surface"]
        if name == "unlined_export_blank_ink_percent":
            row["decision_candidate"] = "Deprecate as an active control; preserve the key until legacy project compatibility is verified."
            row["verification_evidence"] = "tests/test_unlined_left_white_run_20261017.py; tests/test_unlined_line_export.py"
        elif name == "special_pages":
            row["decision_candidate"] = "Do not expose; preserve as legacy compatibility until historical project compatibility is reviewed."
            row["verification_evidence"] = "No active runtime consumer established; historical project fixtures still require review."
        elif name == "PageSection.boundaries":
            row["decision_candidate"] = "Retain as a per-image geometry control; do not merge into the global crop sidecar."
            row["verification_evidence"] = "tests/test_section_publish_retry.py; tests/test_section_verified_publication_phase101.py; tests/test_issue562_atomic_page_sections_20261022.py; tests/test_issue562_tk_section_round63_20261025.py"
        elif surface == "Settings Center / machine-local performance":
            row["decision_candidate"] = "Retain as machine-local; keep outside project Profile and project export settings."
            row["verification_evidence"] = "tests/test_inference_performance.py"
        elif surface == "Settings Center / crop":
            if name in {
                "single_line_crop_merge_by_page", "unlined_export_filter_enabled",
                "unlined_export_filter_blank", "unlined_export_left_white_percent",
            }:
                row["decision_candidate"] = "Retain as an export-specific control; clarify parent/child dependency rather than merging into general OCR settings."
                row["verification_evidence"] = "tests/test_single_line_merge_settings.py; tests/test_unlined_line_export.py; tests/test_unlined_left_white_run_20261017.py; tests/test_ui_unlined_export_controller.py"
            else:
                row["decision_candidate"] = "Retain as a project crop-sidecar control; do not merge into the general AppSettings store."
                row["verification_evidence"] = "tests/test_ui_settings_crop.py; tests/test_issue562_crop_settings_owners.py; scripts/gui_project_roundtrip_smoke.py"
        row["range_review_status"] = (
            "Native owner range/enum rule documented."
            if row.get("valid_range_or_rule") else
            "No explicit range/enum rule recorded; owner review required."
        )
        row["help_review_status"] = (
            "Dedicated help text recorded."
            if row.get("help_text") else "No dedicated help text recorded."
        )
    return rows



def build_precedence_rows() -> list[dict[str, str]]:
    """Curated source-traced precedence/persistence contracts; not guessed from field names."""
    return [
        {
            "layer": "Project AppSettings",
            "storage": "settings.json (managed project) or legacy picture_capture_settings.json",
            "scope": "project",
            "priority_or_precedence": "Authoritative mutable project state when the settings file exists.",
            "rule": "Project open reads AppSettings from settings.json. dictionary_profile.json does not overwrite an existing settings file. When settings.json is absent, a v3 Profile sidecar may bootstrap AppSettings.",
            "writer_or_entrypoint": "Settings Center save; main-window quick save; project switch/close persistence.",
            "reader_or_runtime_owner": "project/state_opening.py; profile/settings_storage_io.py; persistence/project_storage.py",
            "activation_timing": "Project open and subsequent AppSettings-backed operations.",
            "source_evidence": "project/state_opening.py; profile/settings_storage_io.py; persistence/project_storage.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Project Profile sidecar",
            "storage": "dictionary_profile.json",
            "scope": "project semantic Profile",
            "priority_or_precedence": "Fallback for profile selection when settings.json lacks dictionary_profile_id; does not override existing mutable settings. Dictionary grammar overrides are applied only when sidecar preset matches the selected preset.",
            "rule": "v3 Profile components bootstrap settings only when settings.json is absent. With settings.json present, its dictionary_profile_id is authoritative; the sidecar contributes matching grammar/profile metadata, not a second mutable settings source.",
            "writer_or_entrypoint": "Project Profile wizard; Settings Center save.",
            "reader_or_runtime_owner": "profile/dictionary.py::load_dictionary_profile; project/state_opening.py::open_project_state; ocr/page_detection.py",
            "activation_timing": "Project open and each OCR page detection/profile resolution.",
            "source_evidence": "project/state_opening.py; profile/dictionary.py; ocr/page_detection.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Main-window quick settings",
            "storage": "Live AppSettings; explicit save writes project settings.json",
            "scope": "current project",
            "priority_or_precedence": "Mutates the active AppSettings object after candidate validation; does not publish dictionary_profile.json.",
            "rule": "Quick edits are debounced for 450 ms; apply_quick_settings stages a private candidate, validates, then mutates the live object. persist=True calls save_settings, which writes settings.json only. Project switch flushes a pending quick-save.",
            "writer_or_entrypoint": "ui/quick_settings_apply.py::_quick_parameter_changed; apply_quick_settings; main_pdic_persistence.py::save_settings; project_session_workflow.py",
            "reader_or_runtime_owner": "The active project.settings object and consumers of AppSettings.",
            "activation_timing": "After debounce/apply and immediate sync/redraw; disk persistence when persist=True.",
            "source_evidence": "ui/quick_settings_apply.py; ui/main_pdic_persistence.py; ui/project_session_workflow.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Settings Center save",
            "storage": "Crop sidecar, settings.json, dictionary_profile.json, and optional rules file",
            "scope": "current project",
            "priority_or_precedence": "Multiple ordered publications; not one atomic transaction across all files.",
            "rule": "When changed, integrated crop settings publish first; then settings.json; then dictionary_profile.json; then changed headword-filter rules. If a later publication fails after an earlier one committed, the UI marks the outcome uncertain and asks the user to verify disk state.",
            "writer_or_entrypoint": "ui/settings/field_form_runtime.py::SettingsDialog.save",
            "reader_or_runtime_owner": "ui/settings/lifecycle.py; project/state_opening.py; crop/settings.py; profile/dictionary.py",
            "activation_timing": "On Settings Center save/autosave; each file becomes effective when its writer returns.",
            "source_evidence": "ui/settings/field_form_runtime.py; ui/settings/lifecycle.py; crop/settings.py; profile/dictionary.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Project Profile wizard",
            "storage": "settings.json + dictionary_profile.json pair",
            "scope": "current project",
            "priority_or_precedence": "Publishes a paired candidate under the configuration writer lock; live settings are copied only after the disk transaction is verified.",
            "rule": "Wizard step navigation saves recoverable drafts. Final confirmation sets the setup completion version and applies runtime settings. The pair writer prepares both payloads before touching disk and uses the profile-pair publication contract.",
            "writer_or_entrypoint": "profile/wizard_persistence.py::persist_current_profile; publish_current_profile_pair",
            "reader_or_runtime_owner": "project/state_opening.py; profile/dictionary.py",
            "activation_timing": "On each explicit Wizard save point; final apply redraws after successful publication.",
            "source_evidence": "profile/wizard_persistence.py; persistence/profile_pair_publication.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Machine-local inference preferences",
            "storage": "runtime_environment",
            "scope": "machine, not project",
            "priority_or_precedence": "Authoritative for device, oneDNN and CPU worker settings; AppSettings.paddle_device is compatibility storage, not the live UI preference.",
            "rule": "The Settings Center performance panel reads/writes runtime_setting/save_runtime_setting. Saving clears relevant caches; only newly created OCR/TextDetection engines pick up the new values.",
            "writer_or_entrypoint": "ui/settings/inference_performance.py::save_local",
            "reader_or_runtime_owner": "runtime/environment.py; OCR and TextDetection engine lifecycle",
            "activation_timing": "After save and engine recreation.",
            "source_evidence": "ui/settings/inference_performance.py; runtime/environment.py; ocr/paddle_engine_lifecycle.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Project crop sidecar",
            "storage": "_CropSettings.json",
            "scope": "project",
            "priority_or_precedence": "Crop sidecar parallel_workers overrides AppSettings.crop_parallel_workers; AppSettings is the fallback/default source.",
            "rule": "Project crop controls are not standard AppSettings fields. In no-project mode only parallel_workers is copied to AppSettings; the rest of the crop form is not a general user-preference store. Generic top/bottom apply to Section=0 pages.",
            "writer_or_entrypoint": "ui/settings/crop.py::save_integrated_crop_settings; crop/single_line_merge_settings.py; crop/unlined_export_filter_settings.py",
            "reader_or_runtime_owner": "crop/settings.py; crop export workflows",
            "activation_timing": "Subsequent crop/export operations.",
            "source_evidence": "ui/settings/crop.py; crop/settings.py; crop/single_line_merge_settings.py; crop/unlined_export_filter_settings.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Per-image PageSection boundaries",
            "storage": "Per-image page-sections sidecar",
            "scope": "individual image/page",
            "priority_or_precedence": "Section>0 page boundaries supersede generic crop top/bottom; Section=0 means whole page/generic crop bounds.",
            "rule": "The page-list Section editor owns count 0–10 and drag boundaries. Existing bounds are preserved when count is unchanged; a changed count derives equal intervals from effective page geometry. Boundaries are serialized as original-image X/Y segments and converted to canonical vertical coordinates at read time.",
            "writer_or_entrypoint": "ui/page_index_workflow.py::_set_page_section_count; persistence/page_sections.py::write_page_sections",
            "reader_or_runtime_owner": "persistence/page_sections.py; geometry/reading-lane consumers; crop/page operations",
            "activation_timing": "That page's next geometry/reading-lane/crop operation.",
            "source_evidence": "ui/page_index_workflow.py; ui/section_draft.py; persistence/page_sections.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Ordinary auto-layout",
            "storage": "No persistent settings write; page-specific AppSettings copy",
            "scope": "individual page/run",
            "priority_or_precedence": "Selected detected fields override the project baseline only in the returned page-specific copy.",
            "rule": "The function copies AppSettings, detects only when the master is enabled and selected switches exist, and applies selected estimates. It does not mutate or persist project settings; bottom_y is intentionally excluded.",
            "writer_or_entrypoint": "ordinary/auto_layout_policy.py::ordinary_page_layout_settings",
            "reader_or_runtime_owner": "Ordinary line-detection call path.",
            "activation_timing": "Each eligible page/run.",
            "source_evidence": "ordinary/auto_layout_policy.py",
            "confidence": "source-traced",
        },
        {
            "layer": "Legacy crop special_pages map",
            "storage": "_CropSettings.json::special_pages",
            "scope": "legacy compatibility only",
            "priority_or_precedence": "No active runtime precedence established; current code loads and preserves the map but no processing consumer was found.",
            "rule": "This key is not the page-list Section editor and must not be treated as an active per-page override. Preserve until old-project compatibility is reviewed.",
            "writer_or_entrypoint": "ui/settings/crop.py payload preservation; crop/settings.py normalization",
            "reader_or_runtime_owner": "No current runtime consumer established by repository-wide source search.",
            "activation_timing": "No current effect established.",
            "source_evidence": "ui/settings/crop.py; crop/settings.py",
            "confidence": "static no-consumer candidate; historical compatibility review required",
        },
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "settings-surface-audit")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    fields = base.field_defaults()
    surface_rows = build_surface_rows(fields)
    custom_rows = build_custom_control_rows()
    precedence_rows = build_precedence_rows()
    numeric_contracts = _numeric_contract_bounds(set(fields))
    value_types = _appsettings_value_types(set(fields))
    numeric_fields = {
        name for name, (_type_name, is_numeric) in value_types.items() if is_numeric
    }
    spinner_fields = {
        name for name in base.literal_schema_metadata().get("SETTING_SPIN", {})
        if name in numeric_fields
    }
    explicitly_bounded_fields = numeric_fields & (
        set(numeric_contracts) | spinner_fields
    )
    non_user_numeric_triage = {
        "compatibility_storage", "metadata_only", "migration_only",
        "derived_readonly", "workflow_control", "versioned_policy",
    }
    numeric_fields_not_direct_input = {
        name for name in numeric_fields
        if base.REVIEWED_OWNERS.get(name, ("", ""))[0] in non_user_numeric_triage
    }

    for filename, rows in (
        ("settings_surface_inventory.csv", surface_rows),
        ("custom_control_inventory.csv", custom_rows),
        ("settings_precedence_matrix.csv", precedence_rows),
    ):
        with (args.out / filename).open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

    summary = {
        "appsettings_fields": len(fields),
        "surface_inventory_rows": len(surface_rows),
        "surface_row_counts": {
            name: sum(row["surface"] == name for row in surface_rows)
            for name in sorted({row["surface"] for row in surface_rows})
        },
        "quick_controls_with_direct_type": len(_quick_control_types(set(fields))),
        "custom_controls_including_machine_local_and_page_overrides": len(custom_rows),
        "settings_precedence_layers": len(precedence_rows),
        "fields_with_shared_numeric_bounds": len(numeric_contracts),
        "quick_only_numeric_fields": sum("QUICK_ONLY_INPUT_BOUNDS" in value for value in numeric_contracts.values()),
        "reviewed_numeric_fields": sum("REVIEWED_INPUT_BOUNDS" in value for value in numeric_contracts.values()),
        "numeric_appsettings_fields": len(numeric_fields),
        "numeric_fields_with_explicit_range": len(explicitly_bounded_fields),
        "numeric_fields_without_explicit_range": len(numeric_fields - explicitly_bounded_fields),
        "numeric_fields_not_direct_user_input": len(numeric_fields_not_direct_input),
        "numeric_fields_requiring_owner_review": len(
            numeric_fields - explicitly_bounded_fields - numeric_fields_not_direct_input
        ),
        "numeric_surface_rows_without_explicit_range": sum(
            bool(row["numeric_scalar"])
            and not row["spinner_bounds_step"]
            and not row["effective_numeric_bounds"]
            for row in surface_rows
        ),
        "surface_rows_without_literal_help": sum(not row["help_text"] for row in surface_rows),
        "surface_rows_without_literal_spinner_range": sum(not row["spinner_bounds_step"] for row in surface_rows),
        "surface_rows_with_unmapped_targeted_test": sum(
            "No field-specific runtime test" in row["verification_evidence"]
            for row in surface_rows
        ),
        "custom_crop_controls_with_help": sum(row["surface"] == "Settings Center / crop" and bool(row["help_text"]) for row in custom_rows),
        "legacy_controls_not_visible": [row["field"] for row in custom_rows if row["surface"] == "Legacy storage / not a visible control"],
        "limitations": [
            "Static AST references are not proof of a visible or enabled widget.",
            "Dynamic menu loops may create controls whose exact widget type is not statically enumerated.",
            "The inventory does not resolve every Profile seed, project setting, page override or legacy precedence path.",
            "Spinner ranges are presentation hints unless a native validation owner is also cited.",
            "No GUI construction, save/reopen, DPI/scroll, or real export/PDIC parity test is executed by this script.",
            "Review decisions are triage evidence only; no field is deleted or migrated by this inventory.",
        ],
    }
    (args.out / "settings_surface_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
