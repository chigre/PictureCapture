from __future__ import annotations

import pickle
from types import SimpleNamespace

from picture_capture.preprocess import pipeline as image_preprocessing
from picture_capture.preprocess import canvas as canvas_helpers


def test_phase7o_stable_module_reexports_canvas_helpers() -> None:
    assert (
        image_preprocessing._normalize_canvas_alignment
        is canvas_helpers._normalize_canvas_alignment
    )
    assert image_preprocessing.output_canvas_info is canvas_helpers.output_canvas_info


def test_phase7o_output_canvas_info_keeps_historical_callable_path() -> None:
    helper = image_preprocessing.output_canvas_info

    assert helper.__module__ == "picture_capture.preprocess.pipeline"
    assert pickle.loads(pickle.dumps(helper)) is helper


def test_output_canvas_info_keeps_margin_alignment_contract() -> None:
    analysis = SimpleNamespace(crop_box=(10, 20, 110, 220))

    canvas = image_preprocessing.output_canvas_info(
        analysis,
        enabled=True,
        mode="custom",
        requested_width=150,
        requested_height=260,
        margin_top=15,
        margin_bottom=25,
        margin_left=10,
        margin_right=20,
        align_x="right",
        align_y="bottom",
    )

    assert (canvas.width, canvas.height) == (150, 260)
    assert canvas.body_box == (10, 15, 130, 235)
    assert canvas.content_box == (30, 35, 130, 235)
    assert canvas.align_x == "right"
    assert canvas.align_y == "bottom"


def test_output_canvas_info_normalizes_invalid_alignment() -> None:
    analysis = SimpleNamespace(crop_box=(0, 0, 100, 200))

    canvas = image_preprocessing.output_canvas_info(
        analysis,
        enabled=True,
        canvas_width=130,
        canvas_height=230,
        align_x="unexpected",
        align_y="unexpected",
    )

    assert canvas.align_x == "center"
    assert canvas.align_y == "top"
    assert canvas.content_box == (15, 0, 115, 200)


def test_unified_canvas_budget_is_area_based_and_rejects_before_allocation(monkeypatch):
    import pytest
    from PIL import Image
    from picture_capture.preprocess import rendering
    from picture_capture.preprocess.canvas import validate_unified_canvas_size, MAX_UNIFIED_CANVAS_PIXELS
    validate_unified_canvas_size(8000, 10000)
    validate_unified_canvas_size(MAX_UNIFIED_CANVAS_PIXELS, 1)
    for size in [(100000, 100000), (0, 100), (MAX_UNIFIED_CANVAS_PIXELS + 1, 1)]:
        with pytest.raises(ValueError):
            validate_unified_canvas_size(*size)
    analysis = SimpleNamespace(crop_box=(0, 0, 10, 10))
    canvas = canvas_helpers.output_canvas_info(analysis, enabled=True,
                                              canvas_width=100000, canvas_height=100000)
    with Image.new("RGB", (10, 10)) as source:
        content = source.copy()
        monkeypatch.setattr(rendering.Image, "new",
                            lambda *a, **k: pytest.fail("oversized canvas was allocated"))
        with pytest.raises(ValueError, match="安全预算"):
            rendering.processed_image_with_canvas(
                source, analysis, canvas, content_renderer=lambda *_: content,
                canvas_info_factory=canvas_helpers.output_canvas_info)
        with pytest.raises(ValueError):
            content.getpixel((0, 0))
        assert source.getpixel((0, 0)) == (0, 0, 0)
