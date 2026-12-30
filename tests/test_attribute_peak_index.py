from random import Random

import pytest

from picture_capture.ordinary.attribute_peak_index import same_row_peak_pairs, suppress_nearby_peaks


def legacy_nms(peaks, tolerance=15):
    kept = []
    for score, x, y in sorted(peaks, reverse=True):
        if all(abs(y-b) > tolerance or abs(x-a) > tolerance for _, a, b in kept):
            kept.append((score, x, y))
    return kept


def legacy_pairs(first, second, tolerance=8):
    return [(a, b) for a in first for b in second if abs(a[2]-b[2]) <= tolerance]


@pytest.mark.parametrize('seed', range(10))
def test_spatial_index_exact_random_parity(seed):
    rng = Random(seed)
    for size in (0, 1, 20, 200, 600):
        first = [(rng.randrange(5), rng.randrange(-20, 160), rng.randrange(-20, 3000)) for _ in range(size)]
        second = [(rng.randrange(5), rng.randrange(-20, 160), rng.randrange(-20, 3000)) for _ in range(size)]
        assert suppress_nearby_peaks(first) == legacy_nms(first)
        assert list(same_row_peak_pairs(first, second)) == legacy_pairs(first, second)


def test_inclusive_boundaries_duplicates_and_score_ties():
    peaks = [(1, 0, 0), (1, 15, 15), (1, 16, 16), (1, 16, 16), (0, -1, -1)]
    assert suppress_nearby_peaks(peaks) == legacy_nms(peaks)
    second = [(1, 4, 18), (1, 2, 2), (1, 3, 19), (1, 2, 2), (1, 1, 1)]
    first = [(1, 0, 10), (1, 0, 11)]
    assert list(same_row_peak_pairs(first, second)) == legacy_pairs(first, second)


def test_dense_peaks_and_non_monotonic_input():
    first = [(1, x, y) for x in range(5) for y in range(20, -1, -1)]
    second = list(reversed(first))
    assert suppress_nearby_peaks(first) == legacy_nms(first)
    assert list(same_row_peak_pairs(first, second)) == legacy_pairs(first, second)
