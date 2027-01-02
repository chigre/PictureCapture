"""Native opaque indexed PNGs can prove grayscale without scanning RGB."""
from io import BytesIO

from PIL import Image
import pytest

from picture_capture.preprocess import page_pixels as owner
from picture_capture.ui.rgb_resize import _is_exact_gray_rgb


def _png(*, colored=False, used=True, bits=8, orientation=1, transparency=None):
    count = 1 << bits
    with Image.new("P", (96, 64)) as indexed:
        palette = [v for i in range(count) for v in (i, i, i)]
        if colored:
            palette[-3:] = [255, 0, 128]
        indexed.putpalette(palette)
        indexed.putdata([i % (count if used else count - 1) for i in range(96 * 64)])
        exif = indexed.getexif()
        exif[274] = orientation
        options = dict(bits=bits, exif=exif)
        if transparency is not None:
            options["transparency"] = transparency
        stream = BytesIO()
        indexed.save(stream, format="PNG", **options)
        return stream.getvalue()


@pytest.mark.parametrize("bits", [1, 2, 4, 8])
def test_owned_gray_png_proves_exact_equal_rgb_without_mutating_public_input(bits):
    data = _png(bits=bits)
    with Image.open(BytesIO(data)) as public:
        palette, indices = public.getpalette(), public.tobytes()
        with owner.normalize_page_rgb(public) as expected:
            opened = Image.open(BytesIO(data))
            with owner.normalize_owned_decoder_rgb(opened) as actual:
                assert owner.decoder_has_normalized_gray_pixels(opened, owner.normalize_page_rgb)
                assert actual.mode == expected.mode and actual.size == expected.size
                assert actual.info == expected.info and actual.tobytes() == expected.tobytes()
                assert _is_exact_gray_rgb(actual)
        assert public.getpalette() == palette and public.tobytes() == indices


@pytest.mark.parametrize("used", [False, True])
def test_any_colored_palette_entry_uses_conservative_fallback(used):
    data = _png(colored=True, used=used)
    opened = Image.open(BytesIO(data))
    with owner.normalize_owned_decoder_rgb(opened) as actual:
        assert not owner.decoder_has_normalized_gray_pixels(opened, owner.normalize_page_rgb)
        assert _is_exact_gray_rgb(actual) is (not used)


@pytest.mark.parametrize("orientation", [2, 3, 6, 8])
def test_rotated_or_mirrored_decoder_keeps_native_orientation_fallback(orientation):
    data = _png(orientation=orientation)
    with Image.open(BytesIO(data)) as public, owner.normalize_page_rgb(public) as expected:
        opened = Image.open(BytesIO(data))
        with owner.normalize_owned_decoder_rgb(opened) as actual:
            assert not owner.decoder_has_normalized_gray_pixels(opened, owner.normalize_page_rgb)
            assert actual.size == expected.size and actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize("transparent", [0, 255])
def test_binary_transparency_retains_white_backed_proof(transparent):
    data = _png(colored=True, transparency=transparent)
    with Image.open(BytesIO(data)) as public, owner.normalize_page_rgb(public) as expected:
        opened = Image.open(BytesIO(data))
        with owner.normalize_owned_decoder_rgb(opened) as actual:
            assert owner.decoder_has_normalized_gray_pixels(opened, owner.normalize_page_rgb) is (transparent == 255)
            assert actual.tobytes() == expected.tobytes()


def test_short_palette_requires_index_bound():
    with Image.frombytes("P", (2, 2), bytes([0, 1, 0, 2])) as indexed:
        assert not owner._indexed_palette_proves_gray(indexed, [0, 0, 0, 1, 1, 1])
        assert owner._indexed_palette_proves_gray(indexed, [0, 0, 0, 1, 1, 1, 2, 2, 2])


def test_alternate_normalizer_never_receives_native_gray_proof():
    opened = Image.open(BytesIO(_png()))
    def alternate(image):
        return image.convert("RGB")
    with owner.normalize_owned_decoder_rgb(opened, alternate) as actual:
        assert not owner.decoder_has_normalized_gray_pixels(opened, alternate)
        assert actual.mode == "RGB"
