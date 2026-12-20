"""Pixel-exact histogram reuse across all four existing threshold policies."""
import numpy as np
import pytest
from PIL import Image

from picture_capture.preprocess import gray_histogram as owner
from picture_capture.layout import detector_legacy
from picture_capture.ordinary import visual
from picture_capture.refinement import top_edge
from picture_capture.visual import marker_templates


@pytest.mark.parametrize("kind", ["random", "black", "white", "bimodal", "ramp",
                                  "strided", "transposed", "small", "empty",
                                  "uint16", "readonly"])
def test_gray_histogram_exact_counts(kind):
    rng = np.random.default_rng(20261221)
    plane = rng.integers(0, 256, (800, 900), dtype=np.uint8)
    if kind == "black":
        plane.fill(0)
    elif kind == "white":
        plane.fill(255)
    elif kind == "bimodal":
        plane[:] = np.where(plane > 200, 13, 241)
    elif kind == "ramp":
        plane[:] = np.arange(900, dtype=np.int32) % 256
    elif kind == "strided":
        plane = plane[:, ::2]
    elif kind == "transposed":
        plane = plane.T
    elif kind == "small":
        plane = plane[:4, :7]
    elif kind == "empty":
        plane = plane[:0]
    elif kind == "uint16":
        plane = plane.astype(np.uint16) + 512
    elif kind == "readonly":
        plane.setflags(write=False)
    before = plane.tobytes()
    expected = np.bincount(plane.ravel(), minlength=256).astype(np.float64)
    actual = owner.gray_histogram(plane)
    assert actual.dtype == expected.dtype
    np.testing.assert_array_equal(actual, expected)
    assert plane.tobytes() == before


@pytest.mark.parametrize("module, name", [
    (detector_legacy, "_otsu_threshold"),
    (visual, "_otsu"),
    (top_edge, "_otsu_ink_threshold"),
    (marker_templates, "_otsu_threshold"),
])
def test_existing_threshold_formulas_are_unchanged(monkeypatch, module, name):
    rng = np.random.default_rng(20261221)
    fn = getattr(module, name)
    images = [rng.integers(0, 256, (800, 900), dtype=np.uint8),
              np.zeros((800, 900), dtype=np.uint8),
              np.full((800, 900), 255, dtype=np.uint8),
              np.where(rng.random((800, 900)) > .2, 238, 17).astype(np.uint8)]
    expected = []
    with monkeypatch.context() as patch:
        patch.setattr(module, "gray_histogram",
                      lambda gray: np.bincount(gray.ravel(), minlength=256).astype(np.float64))
        expected = [fn(image) for image in images]
    assert [fn(image) for image in images] == expected


def test_large_contiguous_plane_uses_byte_histogram(monkeypatch):
    plane = np.zeros((600, 700), dtype=np.uint8)
    plane[12, 17] = 250
    original = Image.fromarray
    calls = []
    def observed(a, *args, **kwargs):
        calls.append(a)
        return original(a, *args, **kwargs)
    monkeypatch.setattr(Image, "fromarray", observed)
    actual = owner.gray_histogram(plane)
    assert len(calls) == 1 and calls[0] is plane
    assert actual[250] == 1 and actual[0] == plane.size - 1
