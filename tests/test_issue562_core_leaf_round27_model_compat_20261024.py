"""Round 27: historically persisted geometry and crop classes retain exact pickle identity."""
from __future__ import annotations

import ast
from dataclasses import fields, is_dataclass
from pathlib import Path
import pickle

from picture_capture import processing_core as core
from picture_capture.geometry import processing_models
from picture_capture.crop import plan_models
from picture_capture.geometry.layout_transform import LayoutTransform


def test_exact_model_owners_no_root_compat_stubs():
    root = Path(__file__).resolve().parents[1] / "src" / "picture_capture"
    assert len(list(root.glob("*.py"))) == 5
    mapping = {
        "geometry/processing_models.py": {"ColumnPath", "Geometry"},
        "crop/plan_models.py": {
            "CropRecord", "EntryCropPiecePlan", "IllustrationCropPlan",
            "PageCropPlan", "IllustrationCropEvent", "IllustrationSplitResult",
        },
    }
    for relative, names in mapping.items():
        leaf = root / relative
        assert leaf.is_file() and not (root / leaf.name).exists()
        nodes = ast.parse(leaf.read_text(encoding="utf-8")).body
        assert {n.name for n in nodes if isinstance(n, ast.ClassDef)} == names
    core_tree = ast.parse((root / "runtime/processing_core_runtime.py").read_text(encoding="utf-8"))
    assert not any(
        isinstance(n, ast.ClassDef) and n.name in {
            "ColumnPath", "Geometry", "CropRecord", "EntryCropPiecePlan",
            "IllustrationCropPlan", "PageCropPlan", "IllustrationCropEvent",
            "IllustrationSplitResult",
        } for n in core_tree.body
    )


def test_all_model_classes_keep_historical_module_and_same_identity():
    owner = {
        "ColumnPath": processing_models,
        "Geometry": processing_models,
        "CropRecord": plan_models,
        "EntryCropPiecePlan": plan_models,
        "IllustrationCropPlan": plan_models,
        "PageCropPlan": plan_models,
        "IllustrationCropEvent": plan_models,
        "IllustrationSplitResult": plan_models,
    }
    for name, module in owner.items():
        klass = getattr(core, name)
        assert klass is getattr(module, name)
        assert klass.__module__ == "picture_capture.processing_core"
        assert klass.__qualname__ == name
        assert is_dataclass(klass)
        assert pickle.loads(pickle.dumps(klass)) is klass


def test_geometry_preserves_source_coordinate_transforms_and_dataclass_pickles():
    path = core.ColumnPath([(0, 10), (20, 30), (40, 20)])
    assert [path.x_at(y) for y in [-5, 0, 10, 25, 40, 100]] == [10, 10, 20, 28, 20, 20]
    assert path.x_bounds(12, 28) == (22, 30)
    geometry = core.Geometry(
        column_starts=[10], column_widths=[80], top=0, bottom=40,
        column_paths=[path], source_size=(100, 80),
        transform=LayoutTransform("mirror_x"),
    )
    assert geometry.x_at(0, 10) == 20
    assert geometry.x_bounds(0, 12, 28) == (22, 30)
    assert geometry.source_to_canonical(20, 12) == (79, 12)
    restored = pickle.loads(pickle.dumps(geometry))
    assert type(restored) is core.Geometry
    assert type(restored.column_paths[0]) is core.ColumnPath
    assert restored.column_paths[0].points == path.points
    assert restored.source_to_canonical(20, 12) == geometry.source_to_canonical(20, 12)


def test_crop_plan_fields_sequence_compatibility_and_pickle_roundtrip():
    piece = core.EntryCropPiecePlan(0, 1, "词", (2, 3, 30, 40), "(1)")
    picture = core.IllustrationCropPlan(0, "picture", 1, "词", "partial", True, (2, 3, 6, 9))
    plan = core.PageCropPlan([piece], [picture])
    assert [f.name for f in fields(core.PageCropPlan)] == [
        "entry_pieces", "illustrations", "integrate_illustrations", "auxiliary_gaps",
    ]
    assert plan.integrate_illustrations is True and plan.auxiliary_gaps == []
    record = core.CropRecord("page.png", 0, "词", "page_WW_000.png", (2, 3, 30, 40))
    event = core.IllustrationCropEvent("page.png", 0, "pic", "词", "partial", "saved")
    result = core.IllustrationSplitResult([record], [event])
    assert len(result) == 1
    assert list(result) == [record] and result[0] is record
    assert isinstance(result[0], core.CropRecord)
    restored = pickle.loads(pickle.dumps((plan, result)))
    assert type(restored[0]) is core.PageCropPlan
    assert type(restored[1]) is core.IllustrationSplitResult
    assert restored[0].entry_pieces == [piece]
    assert restored[1].records == [record]
    assert restored[1].events == [event]


def test_delegated_dependency_arguments_are_real_dicts_not_nested_sets():
    """Regression for Round 24's deps={{...}} runtime TypeError."""
    root = Path(__file__).resolve().parents[1] / "src" / "picture_capture"
    tree = ast.parse((root / "runtime/processing_core_runtime.py").read_text(encoding="utf-8"))
    expected = {
        "detect_entries", "_refine_existing_entries_with_geometry", "ocr_entries",
    }
    inspected = set()
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name not in expected:
            continue
        calls = [child for child in ast.walk(node) if isinstance(child, ast.Call)]
        keys = [
            keyword for call in calls for keyword in call.keywords
            if keyword.arg == "deps"
        ]
        assert len(keys) == 1, node.name
        value = keys[0].value
        if node.name == "ocr_entries":
            # The legacy and prepared readers share one live dependency map.
            assert isinstance(value, ast.Call)
            assert ast.unparse(value.func) == "_entry_text_reading_deps"
            assert not value.args and not value.keywords
            helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                          and n.name == "_entry_text_reading_deps")
            assert len(helper.body) == 1 and isinstance(helper.body[0], ast.Return)
            value = helper.body[0].value
            first, second = core._entry_text_reading_deps(), core._entry_text_reading_deps()
            assert isinstance(first, dict) and first is not second
            assert first["_page_geometry_context"] is core._page_geometry_context
            assert first["sort_entries_reading_order"] is core.sort_entries_reading_order
        assert isinstance(value, ast.Dict), node.name
        inspected.add(node.name)
    assert inspected == expected

def test_column_path_iterates_adjacent_points_without_changing_interpolation():
    import random

    def previous(points, y):
        if not points:
            return 0
        if y <= points[0][0]:
            return points[0][1]
        if y >= points[-1][0]:
            return points[-1][1]
        for (y0, x0), (y1, x1) in zip(points, points[1:]):
            if y0 <= y <= y1:
                if y1 == y0:
                    return x0
                ratio = (y - y0) / (y1 - y0)
                return round(x0 + ratio * (x1 - x0))
        return points[-1][1]

    rng = random.Random(39)
    for _ in range(150):
        points = [(rng.randrange(-60, 60), rng.randrange(-100, 100))
                  for _ in range(rng.randrange(30))]
        if rng.random() < 0.5:
            points.sort()
        path = core.ColumnPath(points)
        for y in range(-70, 71, 3):
            assert path.x_at(y) == previous(points, y)

    points = [(0, 10), (20, 30)]
    path = core.ColumnPath(points)
    assert path.x_at(10) == 20
    points[1] = (20, 50)
    assert path.x_at(10) == 30  # No stale auxiliary index.
