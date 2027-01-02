"""Compact LA normalization must match the established white RGB canvas."""
from itertools import product

import pytest
from PIL import Image, ImageOps

from picture_capture.preprocess.page_pixels import normalize_page_rgb, normalize_owned_decoder_rgb


def legacy_white_rgb(image):
    with ImageOps.exif_transpose(image) as oriented, oriented.convert("RGBA") as rgba:
        result = Image.new("RGB", rgba.size, "white")
        result.paste(rgba, (0, 0), rgba)
        return result


def test_la_all_gray_alpha_pairs():
    with Image.new("LA", (256, 256)) as image:
        image.putdata(list(product(range(256), repeat=2)))
        before = image.tobytes(), dict(image.info)
        with legacy_white_rgb(image) as expected, normalize_page_rgb(image) as actual:
            assert actual.mode == "RGB"
            assert actual.size == expected.size
            assert actual.tobytes() == expected.tobytes()
            assert actual.info == expected.info
        assert (image.tobytes(), image.info) == before


@pytest.mark.parametrize("orientation", range(1, 9))
def test_la_orientation_metadata_and_owned_decoder(tmp_path, orientation):
    path = tmp_path / "gray.png"
    with Image.new("LA", (37, 29)) as source:
        source.putdata([((i * 37) % 256, (i * 19) % 256) for i in range(37 * 29)])
        exif = source.getexif()
        exif[274] = orientation
        source.save(path, exif=exif, dpi=(300, 300))
    original = path.read_bytes()
    with Image.open(path) as opened:
        with legacy_white_rgb(opened) as expected, normalize_page_rgb(opened) as actual:
            assert (actual.size, actual.info, actual.tobytes()) == (expected.size, expected.info, expected.tobytes())
            assert opened.getexif()[274] == orientation
        assert opened.mode == "LA"
    with Image.open(path) as opened:
        with legacy_white_rgb(opened) as expected:
            with normalize_owned_decoder_rgb(opened) as actual:
                assert (actual.size, actual.info, actual.tobytes()) == (expected.size, expected.info, expected.tobytes())
    assert path.read_bytes() == original
