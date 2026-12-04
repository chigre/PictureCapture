"""Issue #562: physical owner and retired-import contracts, one source scan.

Consolidates layout, crop/overlay, ordinary and evidence ownership checks.
Layout's historical last-component rule and the other relative-root
resolution rules are intentionally distinct; neither is relaxed here.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "picture_capture"
LAYOUT_NAMES = (
    "character_height", "parameter_evidence", "scale_experiment", "step_trace",
    "textbox_leading", "column_drift", "column_indent_recovery",
    "line_start_refinement", "local_indent_visualization", "oversized_ink_continuation",
    "illustration_mask", "mask_source_guard", "reliability", "role_visual_consistency",
    "verified_oversized_heads", "visualization_readability", "details_window",
    "role_provenance", "lane_summary_extension",
)
ORDINARY_NAMES = (
    "cjk_large_heads", "crossing_separator", "final_visual_consistency",
    "independent_indent_rescue", "lane_polarity", "layout_inspector", "marker_ocr_text",
    "oversized_head_guard", "postprocess", "secondary_recovery", "symbol_evidence",
    "unified_diagnostics", "unified_visualization", "vb_brightness", "quick_settings",
)
LAYOUT_OWNERS = {f"layout_{name}": f"layout/{name}.py" for name in LAYOUT_NAMES}
CROP_OVERLAY_OWNERS = {
    "crop_logging": "crop/logging.py",
    "crop_plan_formatting": "crop/plan_formatting.py",
    "crop_preview_display_settings": "crop/preview_display_settings.py",
    "crop_preview_labels": "crop/preview_labels.py",
    "overlay_layout_helpers": "ui/overlay_layout_helpers.py",
    "overlay_line_anchor": "ui/overlay_line_anchor.py",
    "overlay_opacity": "ui/overlay_opacity.py",
}
ORDINARY_OWNERS = {f"ordinary_{name}": f"ordinary/{name}.py" for name in ORDINARY_NAMES}


EVIDENCE_OWNERS = {
    "ordinary_bracket_pair": "ordinary/bracket_pair.py",
    "ordinary_cpu_pool": "ordinary/cpu_pool.py",
    "ordinary_evidence_fusion": "ordinary/evidence_fusion.py",
    "ordinary_gpu_pipeline": "ordinary/gpu_pipeline.py",
    "ordinary_indent_topology": "ordinary/indent_topology.py",
    "ordinary_large_head_evidence": "ordinary/large_head_evidence.py",
    "ordinary_large_head_role_guard": "ordinary/large_head_role_guard.py",
    "ordinary_parallel": "ordinary/parallel.py",
    "ordinary_visual": "ordinary/visual.py",
    "entry_ocr_crop": "ocr/entry_crop.py",
    "entry_ocr_visual_scale": "ocr/entry_visual_scale.py",
    "page_understanding": "layout/page_understanding.py",
    "page_understanding_fusion": "layout/page_understanding_fusion.py",
    "large_head_visual_diagnostics": "ordinary/large_head_visual_diagnostics.py",
    "layout_visualization_role_theme": "layout/visualization_role_theme.py",
}


def test_canonical_owners_exist_and_retired_roots_are_absent():
    owners = {
        **LAYOUT_OWNERS, **CROP_OVERLAY_OWNERS, **ORDINARY_OWNERS,
        **EVIDENCE_OWNERS,
    }
    for former, canonical in owners.items():
        assert (ROOT / canonical).is_file(), canonical
        assert not (ROOT / (former + ".py")).exists(), former


def test_no_retired_layout_crop_overlay_ordinary_or_evidence_imports():
    layout = set(LAYOUT_OWNERS)
    relative_root = set(CROP_OVERLAY_OWNERS) | set(ORDINARY_OWNERS) | set(EVIDENCE_OWNERS)
    forbidden = layout | relative_root
    dotted = {"picture_capture." + old for old in forbidden}
    violations = []
    for path in ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        parent = path.parent.relative_to(ROOT).parts
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    if len(parts) > 1 and parts[0] == "picture_capture" and parts[1] in forbidden:
                        violations.append((str(path), node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level:
                    keep = len(parent) + 1 - node.level
                    resolved = (*parent[:max(0, keep)], *module.split("."))
                else:
                    parts = module.split(".")
                    resolved = tuple(parts[1:] if parts[0] == "picture_capture" else parts)
                if module.split(".")[-1] in layout or (resolved and resolved[0] in relative_root):
                    violations.append((str(path), node.lineno, module))
                if module in {"", "picture_capture"}:
                    for alias in node.names:
                        if alias.name in forbidden:
                            violations.append((str(path), node.lineno, alias.name))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value in dotted:
                    violations.append((str(path), node.lineno, node.value))
    assert not violations, violations[:30]
