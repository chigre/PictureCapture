"""Compact boolean integrals must preserve exact counts through prefix wraparound."""
from dataclasses import asdict

import numpy as np
import pytest

from picture_capture.preprocess import adaptive_denoise as denoise
from picture_capture.preprocess import page_pixels as pixels


@pytest.mark.parametrize('shape', [(0, 5), (5, 0), (1, 1), (1, 19), (19, 1), (321, 297), (513, 521)])
@pytest.mark.parametrize('density', [0.03, 0.8, 1.0])
def test_compact_counts_match_default_across_wraparound(shape, density):
    mask = (np.random.default_rng(541).random(shape) < density)[:, ::-1]
    original = mask.copy()
    radii = ((0, 0), (2, 2), (5, 5), (6, 0), (0, 6), (8, 8), (-3, 4))
    expected = tuple(pixels._iter_box_sums(mask, radii))
    actual = tuple(pixels._iter_box_sums(mask, radii, compact=True))
    for result, reference in zip(actual, expected, strict=True):
        assert result.dtype == np.uint16 and reference.dtype == np.int32
        np.testing.assert_array_equal(result, reference)
    np.testing.assert_array_equal(mask, original)
    # Windows must not alias the integral or one another.
    assert all(not np.shares_memory(actual[0], a) for a in actual[1:])


@pytest.mark.parametrize('dtype', [np.uint8, np.int16, np.float64])
def test_compact_opt_in_keeps_nonboolean_legacy_counts(dtype):
    mask = np.random.default_rng(17).integers(-200, 400, (19, 23)).astype(dtype)
    radii = ((1, 3), (5, 7))
    for result, reference in zip(pixels._iter_box_sums(mask, radii, compact=True),
                                 pixels._iter_box_sums(mask, radii), strict=True):
        assert result.dtype == np.int32
        np.testing.assert_array_equal(result, reference)


@pytest.mark.parametrize('radius, dtype', [((127, 128), np.uint16), ((128, 128), np.int32)])
def test_compact_window_bound(radius, dtype):
    mask = np.ones((260, 263), dtype=bool)
    # 255*257 = 65535 fits; 257*257 = 66049 does not.
    actual = next(pixels._iter_box_sums(mask, (radius,), compact=True))
    assert actual.dtype == dtype
    assert int(actual[130, 130]) == (radius[0] * 2 + 1) * (radius[1] * 2 + 1)
    np.testing.assert_array_equal(actual, pixels._box_sum(mask, *radius))


@pytest.mark.parametrize('strength', ['weak', 'auto', 'strong'])
@pytest.mark.parametrize('density', [0.02, 0.25, 0.9])
def test_denoise_pixels_and_all_diagnostics_match_int32(monkeypatch, strength, density):
    ink = np.random.default_rng(19).random((520, 530)) < density
    original = ink.copy()
    actual, actual_profile = denoise.adaptive_speck_remove_mask(ink, strength=strength)
    observed = []
    original_iter = pixels._iter_box_sums

    def int32_only(mask, radii, **kwargs):
        observed.append(kwargs)
        yield from original_iter(mask, radii)

    monkeypatch.setattr(denoise, '_iter_box_sums', int32_only)
    expected, expected_profile = denoise.adaptive_speck_remove_mask(ink, strength=strength)
    assert observed == [{'compact': True}]
    np.testing.assert_array_equal(actual, expected)
    np.testing.assert_array_equal(ink, original)
    assert asdict(actual_profile) == asdict(expected_profile)


def test_integral_storage_is_narrow_only_for_explicit_opt_in(monkeypatch):
    allocations = []
    original = np.zeros

    def observe(shape, *args, **kwargs):
        allocations.append((shape, kwargs.get('dtype')))
        return original(shape, *args, **kwargs)

    mask = np.ones((101, 103), dtype=bool)
    monkeypatch.setattr(np, 'zeros', observe)
    denoise.adaptive_speck_remove_mask(mask)
    assert allocations[0][1] == np.uint16
    allocations.clear()
    assert pixels._box_sum(mask, 2, 2).dtype == np.int32
    assert allocations[0][1] == np.int32
