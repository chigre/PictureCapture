"""Exact first-ink geometry parity for vectorized row observation."""
import numpy as np
import pytest
from picture_capture.design.page_design import _robust_first_text_x


def old(region, reference):
    if region.ndim != 2 or not region.size:
        return None
    values = []
    for row in region:
        xs = np.flatnonzero(row)
        if xs.size >= max(2, round(reference * .16)):
            values.append(int(xs[0]))
    return int(round(float(np.quantile(np.asarray(values, dtype=float), .12)))) if len(values) >= 6 else None


@pytest.mark.parametrize("shape", [(0, 20), (5, 30), (30, 0), (100, 40), (1100, 150)])
@pytest.mark.parametrize("reference", [8., 39.5, 71., 300.])
def test_first_ink_exact_noncontiguous_and_nonbinary_parity(shape, reference):
    rng = np.random.default_rng(20261220)
    region = rng.integers(-1, 2, size=shape, dtype=np.int8)
    for array in (region, region[:, ::2], region[::-1], region.astype(bool),
                  np.zeros(shape, dtype=bool)):
        assert _robust_first_text_x(array, reference) == old(array, reference)
