"""Issue #562: shared source-space page pixels have one preprocess owner."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter, ImageOps

from picture_capture.preprocess import analysis_image as image_utils
from picture_capture.preprocess import page_pixels as pixels


def test_one_physical_owner_and_historical_function_identity() -> None:
    root = Path(image_utils.__file__).resolve().parents[1]
    assert Path(pixels.__file__).resolve() == root / "preprocess" / "page_pixels.py"
    for name in ("normalize_page_rgb", "_box_sum", "_generic_analysis_ink"):
        assert getattr(image_utils, name) is getattr(pixels, name)
        assert getattr(pixels, name).__module__ == "picture_capture.preprocess.page_pixels"
    source = (root / "preprocess/analysis_image.py").read_text(encoding="utf-8")
    assert not (root / "image_utils.py").exists()
    assert "def normalize_page_rgb(" not in source
    assert "def _box_sum(" not in source
    assert "def _generic_analysis_ink(" not in source


def test_alpha_and_palette_transparency_use_white_backed_source_pixels() -> None:
    rgba = Image.new("RGBA", (3, 2), (0, 0, 0, 0))
    rgba.putpixel((1, 0), (255, 0, 0, 255))
    rgba.putpixel((2, 0), (0, 0, 255, 128))
    before = rgba.tobytes()
    normalized = image_utils.normalize_page_rgb(rgba)
    try:
        assert normalized.mode == "RGB" and normalized.size == (3, 2)
        assert normalized.getpixel((0, 0)) == (255, 255, 255)
        assert normalized.getpixel((1, 0)) == (255, 0, 0)
        assert normalized.getpixel((2, 0)) == (127, 127, 255)
        assert rgba.mode == "RGBA" and rgba.tobytes() == before
    finally:
        normalized.close()
        rgba.close()

    indexed = Image.new("P", (2, 1), 0)
    indexed.putpalette([0, 0, 0, 255, 0, 0] + [0, 0, 0] * 254)
    indexed.info["transparency"] = 0
    indexed.putpixel((1, 0), 1)
    converted = image_utils.normalize_page_rgb(indexed)
    try:
        assert list(converted.get_flattened_data()) == [(255, 255, 255), (255, 0, 0)]
        assert indexed.mode == "P" and indexed.getpixel((0, 0)) == 0
    finally:
        converted.close()
        indexed.close()


def test_exif_orientation_is_detached_and_keeps_exact_reoriented_pixels() -> None:
    image = Image.new("RGB", (2, 3))
    colors = [
        (255, 0, 0), (0, 255, 0),
        (0, 0, 255), (255, 255, 0),
        (0, 255, 255), (255, 0, 255),
    ]
    image.putdata(colors)
    original = image.tobytes()
    orientation = image.getexif()
    orientation[274] = 6
    image.info["exif"] = orientation.tobytes()
    expected = ImageOps.exif_transpose(image)
    normalized = pixels.normalize_page_rgb(image)
    try:
        assert normalized.size == expected.size == (3, 2)
        assert np.array_equal(np.asarray(normalized), np.asarray(expected))
        assert image.size == (2, 3) and image.tobytes() == original
        assert normalized is not image
    finally:
        normalized.close()
        expected.close()
        image.close()


def test_opaque_rgb_is_copied_and_unchanged() -> None:
    image = Image.fromarray(
        np.random.default_rng(562).integers(0, 256, (13, 19, 3), dtype=np.uint8),
        mode="RGB",
    )
    source_bytes = image.tobytes()
    clone = image_utils.normalize_page_rgb(image)
    try:
        assert clone is not image and clone.tobytes() == source_bytes
        clone.putpixel((0, 0), (0, 0, 0))
        assert image.tobytes() == source_bytes
    finally:
        clone.close()
        image.close()


def test_ink_predicate_agrees_exactly_with_historical_signed_arithmetic() -> None:
    rng = np.random.default_rng(20261022)
    for shape in ((1, 1), (13, 17), (64, 35)):
        gray = rng.integers(0, 256, shape, dtype=np.uint8)
        im = Image.fromarray(gray, mode="L")
        try:
            signed = np.asarray(im, dtype=np.int16)
            local = np.asarray(im.filter(ImageFilter.BoxBlur(5)), dtype=np.int16)
            expected = (signed <= 150) | ((signed <= 205) & (signed + 20 <= local))
            np.testing.assert_array_equal(image_utils._generic_analysis_ink(im), expected)
            np.testing.assert_array_equal(pixels._generic_analysis_ink(im, gray), expected)
        finally:
            im.close()


def test_box_sum_preserves_zero_border_counts() -> None:
    source = np.asarray([[1, 0, 1, 0], [0, 1, 0, 1], [1, 1, 0, 0]], dtype=bool)
    expected = np.asarray(
        [
            [
                sum(
                    int(source[y, x])
                    for y in range(max(0, row - 1), min(source.shape[0], row + 2))
                    for x in range(max(0, col - 1), min(source.shape[1], col + 2))
                )
                for col in range(source.shape[1])
            ]
            for row in range(source.shape[0])
        ],
        dtype=np.int32,
    )
    np.testing.assert_array_equal(image_utils._box_sum(source, 1, 1), expected)


def test_leaf_import_before_preprocess_analysis_image_has_no_runtime_dependency_cycle() -> None:
    code = """
import importlib, sys
leaf = importlib.import_module('picture_capture.preprocess.page_pixels')
assert 'picture_capture.preprocess.analysis_image' not in sys.modules
root = importlib.import_module('picture_capture.preprocess.analysis_image')
assert root.normalize_page_rgb is leaf.normalize_page_rgb
assert root._generic_analysis_ink is leaf._generic_analysis_ink
"""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("orientation", range(1, 9))
def test_rgb_normalization_transfers_detached_exif_result(monkeypatch, orientation):
    image = Image.fromarray(
        np.random.default_rng(562).integers(0, 256, (31, 19, 3), dtype=np.uint8),
    )
    exif = image.getexif()
    exif[274] = orientation
    image.info["exif"] = exif.tobytes()
    original_bytes, original_info = image.tobytes(), image.info.copy()
    transpose = ImageOps.exif_transpose
    expected = transpose(image)
    outputs = []

    def observe(source):
        result = transpose(source)
        outputs.append(result)
        return result

    monkeypatch.setattr(ImageOps, "exif_transpose", observe)
    try:
        with pixels.normalize_page_rgb(image) as normalized:
            assert normalized is outputs[0] and normalized is not image
            assert normalized.mode == expected.mode
            assert normalized.size == expected.size
            assert normalized.tobytes() == expected.tobytes()
            assert normalized.info == expected.info
            normalized.putpixel((0, 0), (0, 0, 0))
        assert image.tobytes() == original_bytes
        assert image.info == original_info
        assert image.size == (19, 31)
    finally:
        image.close()
        expected.close()


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "1", "L", "CMYK"])
@pytest.mark.parametrize("orientation", [1, 6, 8])
def test_non_rgb_normalization_keeps_white_backed_pixels(mode, orientation):
    with Image.fromarray(
        np.random.default_rng(562).integers(0, 256, (31, 19, 4), dtype=np.uint8),
    ) as rgba:
        with rgba.convert(mode) as source:
            if mode == "P":
                source.info["transparency"] = 0
            exif = source.getexif()
            exif[274] = orientation
            source.info["exif"] = exif.tobytes()
            before = source.tobytes()
            with ImageOps.exif_transpose(source) as oriented:
                if oriented.has_transparency_data:
                    with oriented.convert("RGBA") as overlay, Image.new("RGBA", overlay.size, "white") as white:
                        with Image.alpha_composite(white, overlay) as composed:
                            expected = composed.convert("RGB")
                else:
                    expected = oriented.convert("RGB")
                with expected, pixels.normalize_page_rgb(source) as normalized:
                    assert normalized.mode == "RGB"
                    assert normalized.size == expected.size
                    assert normalized.tobytes() == expected.tobytes()
            assert source.tobytes() == before

@pytest.mark.parametrize("shape", [(0, 0), (0, 7), (7, 0), (1, 1), (1, 29), (29, 1), (67, 53)])
@pytest.mark.parametrize("dtype", [bool, np.uint8, np.int16])
def test_integral_windows_match_independent_historical_algorithm(shape, dtype):
    rng = np.random.default_rng(541)
    mask = rng.integers(0, 256, shape, dtype=np.uint8).astype(dtype)
    for source in (mask, mask[::-1, ::-1]):
        before = source.copy()
        radii = ((0, 0), (2, 2), (5, 1), (0, 6), (6, 0), (-2, 3), (100, 90))
        actual_windows = tuple(pixels._iter_box_sums(source, radii))
        for (ry, rx), actual in zip(radii, actual_windows):
            ry, rx = max(0, ry), max(0, rx)
            padded = np.pad(np.asarray(source, dtype=np.uint8), ((ry, ry), (rx, rx)))
            integral = np.pad(
                padded.cumsum(axis=0, dtype=np.int32).cumsum(axis=1, dtype=np.int32),
                ((1, 0), (1, 0)),
            )
            h, w = 2 * ry + 1, 2 * rx + 1
            expected = integral[h:, w:] - integral[:-h, w:] - integral[h:, :-w] + integral[:-h, :-w]
            np.testing.assert_array_equal(actual, expected)
            np.testing.assert_array_equal(pixels._box_sum(source, ry, rx), expected)
            assert actual.dtype == np.int32
        np.testing.assert_array_equal(source, before)



@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L"])
@pytest.mark.parametrize("orientation", [1, 6, 8])
def test_owned_file_decoder_releases_pixels_and_preserves_normalized_bytes(tmp_path, mode, orientation):
    path = tmp_path / "source.png"
    with Image.new(mode, (31, 19)) as fixture:
        exif = fixture.getexif()
        exif[274] = orientation
        fixture.save(path, exif=exif)
    with Image.open(path) as before:
        expected = pixels.normalize_page_rgb(before)
    with Image.open(path) as opened:
        actual = pixels.normalize_owned_decoder_rgb(opened)
        assert actual is not opened
        assert actual.size == expected.size and actual.tobytes() == expected.tobytes()
        with pytest.raises(ValueError, match="closed image"):
            opened.getpixel((0, 0))
    actual.close()
    expected.close()


def test_owned_decoder_exception_releases_retained_input(tmp_path):
    path = tmp_path / "source.png"
    Image.new("RGB", (16, 32)).save(path)
    with Image.open(path) as opened:
        def fail(source):
            source.load()
            raise RuntimeError("injected normalizer failure")
        with pytest.raises(RuntimeError, match="injected normalizer failure"):
            pixels.normalize_owned_decoder_rgb(opened, fail)
        with pytest.raises(ValueError, match="closed image"):
            opened.getpixel((0, 0))


def test_owned_decoder_preserves_explicit_identity_transfer():
    source = Image.new("RGB", (8, 8), "white")
    assert pixels.normalize_owned_decoder_rgb(source, lambda value: value) is source
    assert source.getpixel((0, 0)) == (255, 255, 255)
    source.close()


@pytest.mark.parametrize('mode', ['1', 'L', 'LA', 'RGBA'])
@pytest.mark.parametrize('file_format', ['PNG', 'TIFF'])
def test_unrotated_nonpalette_scan_normalizes_without_unused_source_copy(tmp_path, monkeypatch, mode, file_format):
    """A conversion/composite already detaches pixels; do not clone the source first."""
    path = tmp_path / f'scan.{file_format.lower()}'
    with Image.fromarray(np.random.default_rng(157).integers(0, 256, (24, 37, 4), dtype=np.uint8)) as rgba:
        with rgba.convert(mode) as original:
            exif = original.getexif()
            exif[274] = 1
            original.save(path, format=file_format, exif=exif)
    with Image.open(path) as reference:
        with ImageOps.exif_transpose(reference) as oriented:
            if 'A' in oriented.getbands():
                with oriented.convert('RGBA') as overlay, Image.new('RGBA', overlay.size, 'white') as white:
                    with Image.alpha_composite(white, overlay) as combined:
                        expected = combined.convert('RGB')
            else:
                expected = oriented.convert('RGB')
    with Image.open(path) as source:
        source.load()
        metadata = source.info.copy()
        before = source.tobytes()
        copied = []
        actual_copy = Image.Image.copy

        def observe(image):
            if image is source:
                copied.append(image)
            return actual_copy(image)

        monkeypatch.setattr(Image.Image, 'copy', observe)
        with expected, pixels.normalize_page_rgb(source) as normalized:
            assert normalized is not source
            assert normalized.size == expected.size
            assert normalized.tobytes() == expected.tobytes()
            assert normalized.info == expected.info
            assert source.tobytes() == before and source.info == metadata
            assert not copied, 'unused full-source copy before conversion'
            normalized.putpixel((0, 0), (1, 2, 3))
            assert source.tobytes() == before


@pytest.mark.parametrize('mode', ['1', 'L', 'LA', 'RGBA'])
@pytest.mark.parametrize('orientation', [2, 6, 8])
def test_file_scan_rotation_keeps_legacy_pixels_and_metadata(tmp_path, mode, orientation):
    path = tmp_path / 'rotated.tiff'
    with Image.fromarray(np.random.default_rng(941).integers(0, 256, (19, 31, 4), dtype=np.uint8)) as rgba:
        with rgba.convert(mode) as source:
            exif = source.getexif()
            exif[274] = orientation
            source.save(path, exif=exif)
    with Image.open(path) as original:
        with ImageOps.exif_transpose(original) as oriented:
            if 'A' in oriented.getbands():
                with oriented.convert('RGBA') as overlay, Image.new('RGBA', overlay.size, 'white') as white:
                    with Image.alpha_composite(white, overlay) as combined:
                        expected = combined.convert('RGB')
            else:
                expected = oriented.convert('RGB')
    with Image.open(path) as opened:
        with expected, pixels.normalize_page_rgb(opened) as actual:
            assert actual.size == expected.size
            assert actual.tobytes() == expected.tobytes()
            assert actual.info == expected.info


def test_gray_png_transparency_keeps_white_pixel_contract(tmp_path):
    path = tmp_path / 'transparent.png'
    with Image.new('L', (2, 1), 17) as source:
        source.putpixel((1, 0), 128)
        source.save(path, transparency=17)
    with Image.open(path) as opened:
        with pixels.normalize_page_rgb(opened) as actual:
            assert list(actual.get_flattened_data()) == [(255, 255, 255), (128, 128, 128)]
            assert list(opened.get_flattened_data()) == [17, 128]


@pytest.mark.parametrize("suffix", [".png", ".jpg"])
def test_owned_opaque_rgb_decoder_transfers_private_core_without_clone(tmp_path, suffix):
    from PIL import Image
    from picture_capture.preprocess.page_pixels import normalize_owned_decoder_rgb, normalize_page_rgb

    path = tmp_path / ("scan" + suffix)
    with Image.new("RGB", (40, 30), (71, 53, 91)) as generated:
        generated.putpixel((1, 2), (12, 130, 72))
        exif = Image.Exif()
        exif[274] = 1
        generated.save(path, exif=exif, dpi=(300, 300))

    original_bytes = path.read_bytes()
    with Image.open(path) as baseline:
        expected = normalize_page_rgb(baseline)
    with Image.open(path) as opened:
        opened.load()
        owned_core = opened.im
        result = normalize_owned_decoder_rgb(opened)
        with pytest.raises(ValueError, match="closed"):
            _ = opened.im
    try:
        assert type(result) is Image.Image
        assert result.im is owned_core  # no full-scan copy, decoder retired
        assert result.mode == expected.mode and result.size == expected.size
        assert result.tobytes() == expected.tobytes()
        assert result.info == expected.info
        result.putpixel((0, 0), (1, 2, 3))
        assert result.getpixel((0, 0)) == (1, 2, 3)
        assert path.read_bytes() == original_bytes
        # The detached plain Image remains usable even after the source
        # file and decoder are gone; no mapped/lazy file pixels retained.
        path.unlink()
        assert result.getpixel((0, 0)) == (1, 2, 3)
    finally:
        result.close()
        expected.close()


@pytest.mark.parametrize("suffix,orientation", [(".png", 6), (".jpg", 8)])
def test_owned_rotated_rgb_decoder_keeps_exif_normalization(tmp_path, suffix, orientation):
    from PIL import Image
    from picture_capture.preprocess.page_pixels import normalize_owned_decoder_rgb, normalize_page_rgb

    path = tmp_path / ("rotate" + suffix)
    with Image.new("RGB", (42, 29), (20, 51, 72)) as generated:
        generated.putpixel((5, 6), (200, 10, 70))
        exif = Image.Exif()
        exif[274] = orientation
        generated.save(path, exif=exif)
    with Image.open(path) as baseline:
        expected = normalize_page_rgb(baseline)
    with Image.open(path) as opened:
        actual = normalize_owned_decoder_rgb(opened)
    try:
        assert type(actual) is Image.Image
        assert actual.size == expected.size and actual.tobytes() == expected.tobytes()
        assert actual.info == expected.info
    finally:
        actual.close()
        expected.close()


@pytest.mark.parametrize("kind", ["transparent-rgb", "animated-rgb", "tiff"])
def test_owned_rgb_transfer_does_not_borrow_unsupported_decoder_pixels(tmp_path, kind):
    from PIL import Image
    from picture_capture.preprocess.page_pixels import normalize_owned_decoder_rgb, normalize_page_rgb

    path = tmp_path / ("scan.tiff" if kind == "tiff" else "scan.png")
    with Image.new("RGB", (40, 30), (0, 0, 0)) as generated:
        generated.putpixel((2, 3), (12, 130, 72))
        if kind == "transparent-rgb":
            generated.save(path, transparency=(0, 0, 0))
        elif kind == "animated-rgb":
            with Image.new("RGB", generated.size, "white") as next_frame:
                generated.save(path, save_all=True, append_images=[next_frame], duration=100)
        else:
            generated.save(path)
    with Image.open(path) as baseline:
        expected = normalize_page_rgb(baseline)
    with Image.open(path) as opened:
        opened.load()
        original_core = opened.im
        actual = normalize_owned_decoder_rgb(opened)
    try:
        assert actual.im is not original_core
        assert actual.size == expected.size and actual.tobytes() == expected.tobytes()
        assert actual.info == expected.info
    finally:
        actual.close()
        expected.close()



@pytest.mark.parametrize("count", [2, 4, 17, 128, 256])
@pytest.mark.parametrize("transparent_last", [False, True])
def test_indexed_png_binary_transparency_fast_path_exact_pixels_and_ownership(tmp_path, count, transparent_last):
    """Short, full and arbitrary color palettes preserve the historical alpha result."""
    rng = np.random.default_rng(20261220 + count)
    path = tmp_path / "indexed.png"
    alpha = count - 1 if transparent_last else 0
    with Image.new("P", (17, 29)) as source:
        source.putpalette(rng.integers(0, 256, count * 3, dtype=np.uint8).tolist())
        source.putdata(rng.integers(0, count, 17*29).tolist())
        source.save(path, transparency=alpha, dpi=(300, 300))
    with Image.open(path) as opened:
        opened.load()
        before = (opened.tobytes(), opened.getpalette(), dict(opened.info))
        with ImageOps.exif_transpose(opened) as oriented, oriented.convert("RGBA") as overlay:
            with Image.new("RGB", overlay.size, "white") as expected:
                expected.paste(overlay, (0, 0), overlay)
                with pixels.normalize_page_rgb(opened) as actual:
                    assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
                        expected.mode, expected.size, expected.info, expected.tobytes())
                    actual.putpixel((0, 0), (1, 2, 3))
        assert (opened.tobytes(), opened.getpalette(), dict(opened.info)) == before
        # A direct call establishes eligibility, rather than passing on fallback alone.
        candidate = pixels._normalize_binary_transparent_indexed_png(opened)
        assert candidate is not None
        candidate.close()


@pytest.mark.parametrize("case", ["alpha_table", "rotated", "opaque", "animated"])
def test_indexed_png_binary_specialization_rejects_other_cases(tmp_path, case):
    path = tmp_path / "complex.png"
    with Image.new("P", (13, 19)) as image:
        image.putpalette([0, 0, 0, 255, 0, 0, 0, 255, 0] + [0] * 759)
        image.putdata([i % 3 for i in range(13 * 19)])
        options = {}
        if case == "alpha_table":
            options["transparency"] = bytes([0, 128, 255])
        elif case == "rotated":
            options["transparency"] = 0
            exif = Image.Exif()
            exif[274] = 6
            options["exif"] = exif
        if case == "animated":
            with image.copy() as second:
                second.putpixel((0, 0), 2)
                image.save(path, save_all=True, append_images=[second], transparency=0)
        else:
            image.save(path, **options)
    with Image.open(path) as opened:
        assert pixels._normalize_binary_transparent_indexed_png(opened) is None
        with ImageOps.exif_transpose(opened) as oriented:
            if oriented.has_transparency_data:
                with oriented.convert("RGBA") as overlay:
                    expected = Image.new("RGB", overlay.size, "white")
                    expected.paste(overlay, (0, 0), overlay)
            else:
                expected = oriented.convert("RGB")
        with expected, pixels.normalize_page_rgb(opened) as actual:
            assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
                expected.mode, expected.size, expected.info, expected.tobytes())



@pytest.mark.parametrize("count", [2, 17, 256])
@pytest.mark.parametrize("colored", [False, True])
def test_owned_indexed_gray_witness_is_exact_and_not_user_metadata(tmp_path, count, colored):
    path = tmp_path / "indexed.png"
    with Image.new("P", (37, 51)) as scan:
        palette = [value for i in range(count) for value in (i, i, i)]
        # Even a colored transparent index becomes white. A single colored
        # opaque pixel must veto grayscale despite otherwise monochrome data.
        palette[0:3] = [19, 71, 201]
        if colored:
            palette[3:6] = [1, 2, 3]
        scan.putpalette(palette)
        scan.putpixel((1, 1), 1)
        scan.putpixel((36, 50), count - 1)
        scan.save(path, transparency=0)
    with Image.open(path) as source:
        before = dict(source.info)
        expected = pixels.normalize_page_rgb(source)
        assert dict(source.info) == before
        assert not pixels.decoder_has_normalized_gray_pixels(source, pixels.normalize_page_rgb)
    with Image.open(path) as owned:
        normalized = pixels.normalize_owned_decoder_rgb(owned)
        known_gray = pixels.decoder_has_normalized_gray_pixels(owned, pixels.normalize_page_rgb)
        assert known_gray is (not colored)
        assert not pixels.decoder_has_normalized_gray_pixels(owned, lambda x: x.convert("RGB"))
    with expected, normalized:
        assert (normalized.size, normalized.info, normalized.tobytes()) == (
            expected.size, expected.info, expected.tobytes())
        from picture_capture.ui.rgb_resize import resize_rgb_channels
        size = (13, 17)
        with normalized.resize(size, Image.Resampling.LANCZOS) as reference:
            with resize_rgb_channels(normalized, size, Image.Resampling.LANCZOS,
                                     grayscale=known_gray) as actual:
                assert actual.tobytes() == reference.tobytes()


def test_indexed_gray_proof_is_optional_and_fails_closed(tmp_path, monkeypatch):
    path = tmp_path / "indexed.png"
    with Image.new("P", (11, 13)) as scan:
        scan.putpalette([0, 0, 0, 255, 255, 255])
        scan.save(path, transparency=0)
    with Image.open(path) as source:
        expected = pixels.normalize_page_rgb(source)
    def unavailable(*args):
        raise MemoryError("optional extrema proof unavailable")
    with Image.open(path) as owned:
        monkeypatch.setattr(owned, "getextrema", unavailable)
        actual = pixels.normalize_owned_decoder_rgb(owned)
        assert not pixels.decoder_has_normalized_gray_pixels(owned, pixels.normalize_page_rgb)
    with expected, actual:
        assert actual.info == expected.info and actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize("colored", [False, True])
def test_owned_writable_indexed_decoder_avoids_index_plane_copy(tmp_path, monkeypatch, colored):
    path = tmp_path / "owned.png"
    with Image.new("P", (137, 191)) as scan:
        scan.putpalette([17, 19, 23, 80, 80, 90 if colored else 80, 200, 200, 200])
        scan.putdata([i % 3 for i in range(137 * 191)])
        scan.save(path, transparency=0, dpi=(300, 300))
    original_bytes = path.read_bytes()
    with Image.open(path) as source:
        expected = pixels.normalize_page_rgb(source)
    with Image.open(path) as owned:
        owned.load()
        assert not owned.readonly and getattr(owned, "map", None) is None
        def forbidden_copy():
            raise AssertionError("unnecessary full-page index-plane copy")
        monkeypatch.setattr(owned, "copy", forbidden_copy)
        actual = pixels.normalize_owned_decoder_rgb(owned)
        assert pixels.decoder_has_normalized_gray_pixels(owned, pixels.normalize_page_rgb) is (not colored)
    with expected, actual:
        assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
            expected.mode, expected.size, expected.info, expected.tobytes())
    assert path.read_bytes() == original_bytes


@pytest.mark.parametrize("count", [2, 3, 16, 128, 256])
@pytest.mark.parametrize("gray", [False, True])
@pytest.mark.parametrize("partial", [False, True])
def test_indexed_png_alpha_table_exact_owned_and_public(tmp_path, count, gray, partial, monkeypatch):
    """Byte-for-byte white compositing, including omitted opaque entries."""
    rng = np.random.default_rng(20261231 + count)
    path = tmp_path / "alpha-table.png"
    palette = rng.integers(0, 256, (count, 3), dtype=np.uint8)
    if gray:
        palette[:] = palette[:, :1]
    else:
        palette[1] = [0, 50, 200]
    alpha = bytes([0, 128] + rng.integers(0, 256, count - 2, dtype=np.uint8).tolist())
    if partial:
        alpha = alpha[:2]
    with Image.new("P", (33, 53)) as source:
        source.putpalette(palette.ravel().tolist())
        source.putdata([i % count for i in range(33 * 53)])
        source.save(path, transparency=alpha, dpi=(300, 300))
    raw = path.read_bytes()
    with Image.open(path) as opened:
        opened.load()
        before = (opened.tobytes(), opened.getpalette("RGBA"), dict(opened.info))
        with ImageOps.exif_transpose(opened) as oriented, oriented.convert("RGBA") as overlay:
            expected = Image.new("RGB", overlay.size, "white")
            expected.paste(overlay, (0, 0), overlay)
        candidate = pixels._normalize_indexed_alpha_table_png(opened)
        assert candidate is not None
        with candidate, pixels.normalize_page_rgb(opened) as actual:
            assert (candidate.mode, candidate.size, candidate.info, candidate.tobytes()) == (
                expected.mode, expected.size, expected.info, expected.tobytes())
            assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
                expected.mode, expected.size, expected.info, expected.tobytes())
            actual.putpixel((0, 0), (1, 2, 3))
        assert (opened.tobytes(), opened.getpalette("RGBA"), dict(opened.info)) == before
    with Image.open(path) as owned:
        owned.load()
        assert not owned.readonly and getattr(owned, "map", None) is None
        def forbidden_copy():
            raise AssertionError("unexpected full index-plane copy")
        monkeypatch.setattr(owned, "copy", forbidden_copy)
        actual = pixels.normalize_owned_decoder_rgb(owned)
        assert pixels.decoder_has_normalized_gray_pixels(owned, pixels.normalize_page_rgb) is gray
    with expected, actual:
        assert (actual.mode, actual.size, actual.info, actual.tobytes()) == (
            expected.mode, expected.size, expected.info, expected.tobytes())
        from picture_capture.ui.rgb_resize import resize_rgb_channels
        with actual.resize((13, 17), Image.Resampling.LANCZOS) as baseline:
            with resize_rgb_channels(actual, (13, 17), Image.Resampling.LANCZOS,
                                     grayscale=gray) as resized:
                assert resized.tobytes() == baseline.tobytes()
    assert path.read_bytes() == raw


def test_alpha_table_integer_rounding_for_every_channel_and_opacity():
    channel = np.tile(np.arange(256, dtype=np.uint8), 256)
    opacity = np.repeat(np.arange(256, dtype=np.uint8), 256)
    with (Image.frombytes("L", (256, 256), channel.tobytes()) as luminance,
          Image.frombytes("L", (256, 256), opacity.tobytes()) as mask,
          Image.new("L", (256, 256), 255) as expected):
        expected.paste(luminance, (0, 0), mask)
        c, a = channel.astype(np.int32), opacity.astype(np.int32)
        assert np.array_equal(np.asarray(expected).ravel(),
                              (c * a + 255 * (255 - a) + 127) // 255)


@pytest.mark.parametrize("case", ["rotated", "animated", "unproved_extent", "not_native"])
def test_alpha_table_unsupported_cases_keep_general_normalizer(tmp_path, monkeypatch, case):
    path = tmp_path / "fallback.png"
    with Image.new("P", (13, 19)) as source:
        source.putpalette([10, 20, 30, 50, 80, 90])
        source.putdata([i % 2 for i in range(13 * 19)])
        options = {"transparency": bytes([0, 128])}
        if case == "rotated":
            exif = Image.Exif()
            exif[274] = 6
            options["exif"] = exif
        if case == "animated":
            with source.copy() as second:
                second.putpixel((0, 0), 1)
                source.save(path, save_all=True, append_images=[second], **options)
        else:
            source.save(path, **options)
    with Image.open(path) as opened:
        opened.load()
        if case == "unproved_extent":
            # Force a short palette and simulate an unavailable extent proof.
            monkeypatch.setattr(opened, "getpalette", lambda *args: [10, 20, 30, 50, 80, 90])
            def unavailable():
                raise MemoryError("extent proof unavailable")
            monkeypatch.setattr(opened, "getextrema", unavailable)
        if case == "not_native":
            with opened.copy() as plain:
                plain.format = "PNG"
                assert pixels._normalize_indexed_alpha_table_png(plain) is None
            return
        assert pixels._normalize_indexed_alpha_table_png(opened) is None


@pytest.mark.parametrize("orientation", [1, 6])
def test_rgba_palette_without_transparency_info_is_white_backed(orientation):
    """Pillow 13.1's decoded alpha palette also exists on plain P images."""
    with Image.new("P", (3, 1)) as source:
        source.putpalette([0, 0, 0, 0, 0, 0, 255, 128, 17, 31, 47, 255],
                          rawmode="RGBA")
        source.putdata([0, 1, 2])
        if orientation != 1:
            exif = source.getexif()
            exif[274] = orientation
            source.info["exif"] = exif.tobytes()
        assert "transparency" not in source.info
        before = source.tobytes(), source.getpalette("RGBA"), dict(source.info)
        with pixels.normalize_page_rgb(source) as actual:
            assert actual.size == ((3, 1) if orientation == 1 else (1, 3))
            assert list(actual.get_flattened_data()) == [(255, 255, 255), (127, 127, 255), (17, 31, 47)]
        assert (source.tobytes(), source.getpalette("RGBA"), dict(source.info)) == before
