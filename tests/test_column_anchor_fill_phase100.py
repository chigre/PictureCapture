"""Linear nearest reliable anchor fill retains the original geometry policy."""
import random
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageOps
import pytest

from picture_capture.geometry import column_path_tracking as owner
from picture_capture.geometry.processing_models import ColumnPath


def reference(raw_x, nominal_x):
    reliable = [value for value in raw_x if value is not None]
    if not reliable:
        return [nominal_x for _ in raw_x]
    filled = []
    for index, value in enumerate(raw_x):
        if value is not None:
            filled.append(value)
            continue
        nearest = min(
            (j for j, candidate in enumerate(raw_x) if candidate is not None),
            key=lambda j: abs(j - index),
        )
        filled.append(int(raw_x[nearest]))
    return filled


@pytest.mark.parametrize("raw", [[], [None], [3], [None] * 50, list(range(50)),
                               [None, -7, None, 3, None], [0, None, None, None, 4]])
def test_fill_edge_cases(raw):
    original = list(raw)
    actual = owner._fill_missing_anchors(raw, 99)
    assert actual == reference(raw, 99)
    assert raw == original and actual is not raw


def test_random_anchor_sequences():
    rng = random.Random(100)
    for _ in range(10000):
        n = rng.randrange(100)
        raw = [None if rng.random() < .6 else rng.randrange(-100, 100) for _ in range(n)]
        assert owner._fill_missing_anchors(raw, 32) == reference(raw, 32)


@pytest.mark.parametrize("density", [0, 1, 3, 7])
def test_full_tracking_pipeline_on_sparse_mask(density, monkeypatch):
    """Actual tracker and NumPy operations; inject only deterministic mask and policy."""
    dark = np.zeros((640, 240), dtype=bool)
    if density:
        for block in range(64):
            if block % density == 0:
                for col in (30, 140):
                    x = col + block % 9
                    dark[block * 10 + 1:block * 10 + 5, x:x + 3] = True
    image = Image.fromarray((~dark * 255).astype(np.uint8))
    observed = []
    def smooth(values, step, *, nominal_x):
        observed.append(list(values))
        return list(values)
    deps = dict(_source_px=int, _adaptive_dark_mask=lambda *args: dark,
                _COLUMN_TRACK_ADAPTIVE_BLOCK=11, _COLUMN_TRACK_ADAPTIVE_C=5,
                _column_tracking_dimensions=lambda *args: (18, 10, 4),
                _smooth_track=smooth, ColumnPath=ColumnPath, np=np, ImageOps=ImageOps)
    args = (image, .75, [30, 140], [90, 90], 0, 640,
            SimpleNamespace(follow_column_deformation=True, body_indent=10), 1)
    try:
        expected = None
        with monkeypatch.context() as patch:
            patch.setattr(owner, "_fill_missing_anchors", reference)
            expected = owner.estimate_column_paths(*args, deps=deps)
        before = list(observed)
        observed.clear()
        actual = owner.estimate_column_paths(*args, deps=deps)
        assert actual == expected and observed == before
        assert len(actual) == 2 and all(len(path.points) == 66 for path in actual)
    finally:
        image.close()
