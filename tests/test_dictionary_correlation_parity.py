"""Exact legacy correlation parity, including blank and tile-edge cases."""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from picture_capture.detection import dictionary_patterns as owner


def legacy_window_sum(a, h, w):
    integ = np.pad(a.cumsum(0, dtype=np.float64).cumsum(1, dtype=np.float64),
                   ((1, 0), (1, 0)))
    return integ[h:, w:] - integ[:-h, w:] - integ[h:, :-w] + integ[:-h, :-w]


def legacy_correlation(image, template, *, min_std=0.0):
    h, w = template.shape
    ih, iw = image.shape
    if ih < h or iw < w:
        return np.empty((0, 0))
    centered = template.astype(np.float64) - float(template.mean())
    energy = float(np.square(centered).sum())
    if energy < 1e-9:
        return np.zeros((ih-h+1, iw-w+1))
    shape = (owner._fast_fft_size(ih+h-1), owner._fast_fft_size(iw+w-1))
    corr = np.fft.irfft2(np.fft.rfft2(image, s=shape, axes=(0, 1)) *
                         np.fft.rfft2(centered[::-1, ::-1], s=shape, axes=(0, 1)),
                         s=shape, axes=(0, 1))[h-1:ih, w-1:iw]
    sums = legacy_window_sum(image, h, w)
    variances = np.maximum(0., legacy_window_sum(image*image, h, w)-sums*sums/(h*w))
    denom = np.sqrt(variances*energy)
    valid = (denom > 1e-8) & (variances >= h*w*min_std**2)
    return np.clip(np.divide(corr, denom, out=np.zeros_like(corr), where=valid), -1., 1.)


def assert_exact(actual, expected):
    assert actual.shape == expected.shape and actual.dtype == expected.dtype
    assert np.array_equal(actual, expected, equal_nan=True)
    # longdouble can have platform-dependent padding bytes.
    if actual.dtype in (np.float32, np.float64):
        assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize("dtype", [np.float32, np.float64, np.uint8, np.int16,
                                   np.float16, np.longdouble])
def test_correlation_and_integrals_match_legacy(dtype):
    rng = np.random.default_rng(541)
    for i in range(32):
        image = rng.integers(0, 256, (rng.integers(10, 45), rng.integers(10, 45))).astype(dtype)
        if np.issubdtype(dtype, np.floating):
            image /= 255
        if i % 4 == 0:
            image[:] = 1
        if i % 3 == 0:
            image = image[:, ::-1]
        if i % 5 == 0:
            image = image.T
        template = rng.random((rng.integers(1, 10), rng.integers(1, 10)), dtype=np.float32)
        if i % 7 == 0:
            template[:] = 1
        h, w = template.shape
        assert_exact(owner._window_sum(image, h, w), legacy_window_sum(image, h, w))
        before = image.copy()
        for threshold in (0., .035, .15):
            assert_exact(owner.normalized_correlation(image, template, min_std=threshold),
                         legacy_correlation(image, template, min_std=threshold))
        assert np.array_equal(image, before)


@pytest.mark.parametrize("kind", ["white", "black", "low_contrast"])
def test_invalid_tiles_do_not_invoke_fft(monkeypatch, kind):
    rng = np.random.default_rng(542)
    image = np.ones((799, 300), dtype=np.float32)
    if kind == "black":
        image[:] = 0
    elif kind == "low_contrast":
        image = image * .98 + rng.random(image.shape, dtype=np.float32) * .02
    template = rng.random((32, 31), dtype=np.float32)
    expected = legacy_correlation(image, template, min_std=owner.MIN_INK_STD)
    assert not expected.any()
    def forbidden(*args, **kwargs):
        pytest.fail("FFT performed despite every denominator being rejected")
    monkeypatch.setattr(np.fft, "rfft2", forbidden)
    assert_exact(owner.normalized_correlation(image, template, min_std=owner.MIN_INK_STD),
                 expected)


def test_tile_boundary_rare_ink_is_not_skipped(monkeypatch):
    # Both fully blank and nonempty overlapping tiles. One small glyph at
    # the tile boundary is sufficient; do not infer a blank tile by samples.
    image = np.ones((2450, 96), dtype=np.float32)
    template = np.ones((8, 8), dtype=np.float32)
    template[2, 5] = 0
    y = owner.TILE_ROWS - 3
    image[y:y+8, 35:43] = template
    actual = owner._tiled_correlation(image, template)
    assert actual[y, 35] > .99
    monkeypatch.setattr(owner, "normalized_correlation", legacy_correlation)
    assert_exact(actual, owner._tiled_correlation(image, template))


def test_actual_attribute_pair_page_parity(monkeypatch):
    from picture_capture.ordinary import attribute_pair_layout as pair
    from test_ordinary_attribute_pair_layout import fixture
    page, profile = fixture()
    with page:
        actual = pair.match_attribute_pair_layout(page, [0, 300, 600], [300]*3, profile, threshold=.90)
        assert [(h.column, h.y) for h in actual] == [(0, 80), (1, 180), (2, 280)]
        separators = pair.refine_attribute_pair_separators(page, actual, [300]*3, profile)
        monkeypatch.setattr(owner, "normalized_correlation", legacy_correlation)
        expected = pair.match_attribute_pair_layout(page, [0, 300, 600], [300]*3, profile, threshold=.90)
        assert actual == expected
        assert separators == pair.refine_attribute_pair_separators(page, expected, [300]*3, profile)


def test_actual_auxiliary_and_section_roles_parity(monkeypatch):
    with Image.new("L", (36, 36), 255) as glyph, Image.new("L", (900, 1800), 255) as page:
        draw = ImageDraw.Draw(glyph)
        draw.rectangle((2, 2, 33, 33), outline=0, width=4)
        draw.line((4, 15, 31, 15), fill=0, width=4)
        draw.line((14, 4, 14, 31), fill=0, width=4)
        for left in (0, 300, 600):
            for top in (100, 762, 1640):
                page.paste(glyph, (left+102, top))
        samples = [owner.make_pattern(glyph, page.width, role, column_center=.4)
                   for role in ("auxiliary", "section")]
        geometry = SimpleNamespace(column_starts=[0, 300, 600], column_widths=[300]*3, bottom=page.height)
        thresholds = {"auxiliary": .80, "section": .90}
        actual = {mode: owner.match_dictionary_patterns(page, geometry, samples, mode=mode, threshold=thresholds)
                  for mode in ("auxiliary", "section", "both")}
        monkeypatch.setattr(owner, "normalized_correlation", legacy_correlation)
        expected = {mode: owner.match_dictionary_patterns(page, geometry, samples, mode=mode, threshold=thresholds)
                    for mode in actual}
        assert actual == expected
        assert actual["both"][0] == actual["auxiliary"][0]
        assert actual["both"][1] == actual["section"][1]
        assert actual["both"][0] and actual["both"][1] is not None
        assert actual["both"][1].column_index == 1
