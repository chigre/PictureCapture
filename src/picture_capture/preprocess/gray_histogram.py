"""Exact grayscale frequency counts without a full int64 expansion.

For contiguous large uint8 planes, Pillow's L histogram directly consumes
byte pixels. The small-array, noncontiguous and non-uint8 cases retain the
original NumPy semantics (including its errors and number of bins). The
returned histogram is always independent float64 data.
"""
from __future__ import annotations

import numpy as np
from PIL import Image


def gray_histogram(gray: np.ndarray) -> np.ndarray:
    if (type(gray) is np.ndarray and gray.dtype == np.uint8
            and gray.ndim == 2 and gray.flags.c_contiguous
            and 262_144 <= gray.size <= 32_000_000):
        # L mode uses the buffer directly when available. Avoid bincount's
        # implicit conversion of every byte into a platform integer.
        # The bounded area also stays well within Pillow's histogram counters.
        with Image.fromarray(gray) as plane:
            return np.asarray(plane.histogram(), dtype=np.float64)
    return np.bincount(gray.ravel(), minlength=256).astype(np.float64)
