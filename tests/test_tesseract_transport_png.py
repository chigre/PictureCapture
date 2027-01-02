"""Transient Tesseract compression preserves the actual normalized PNG."""
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from picture_capture.ocr.tesseract_subprocess import encode_tesseract_png
from picture_capture.preprocess.page_pixels import normalize_page_rgb


@pytest.mark.parametrize("kind", ["rgb", "gray", "transparent", "rotated", "noisy", "small"])
def test_engine_transport_preserves_decoded_pixels_and_png_metadata(kind):
    size = (640, 512) if kind != "small" else (80, 40)
    rng = np.random.default_rng(20261221)
    with Image.new("RGB", size, "white") as image:
        if kind == "gray":
            source = image.convert("L")
        elif kind == "transparent":
            source = image.convert("RGBA")
            source.putpixel((2, 3), (27, 83, 17, 0))
        elif kind == "noisy":
            source = Image.fromarray(rng.integers(224, 256, (size[1], size[0]), dtype=np.uint8)).convert("RGB")
        else:
            source = image.copy()
        with source:
            source.info["dpi"] = (300, 300)
            source.putpixel((4, 5), 0 if source.mode == "L" else
                            ((0, 0, 0, 127) if source.mode == "RGBA" else (0, 0, 0)))
            if kind == "rotated":
                source.getexif()[274] = 6
            before = (source.mode, source.size, source.tobytes(), dict(source.info))
            with normalize_page_rgb(source) as old, BytesIO() as buffer:
                old.save(buffer, format="PNG")
                baseline = buffer.getvalue()
            candidate = encode_tesseract_png(
                source, normalize_rgb=normalize_page_rgb, buffer_factory=BytesIO)
            with Image.open(BytesIO(baseline)) as expected, Image.open(BytesIO(candidate)) as actual:
                assert (expected.mode, expected.size, expected.info, expected.tobytes()) == (
                    actual.mode, actual.size, actual.info, actual.tobytes())
            if kind == "small":
                assert candidate == baseline
            assert (source.mode, source.size, source.tobytes(), dict(source.info)) == before


@pytest.mark.parametrize("custom", [False, True])
def test_large_native_transport_uses_fast_compression_but_injected_does_not(monkeypatch, custom):
    saved = []
    original = Image.Image.save
    def observed(self, *args, **kw):
        saved.append(dict(kw))
        return original(self, *args, **kw)
    monkeypatch.setattr(Image.Image, "save", observed)
    normalizer = (lambda image: normalize_page_rgb(image)) if custom else normalize_page_rgb
    with Image.new("RGB", (640, 512), "white") as image:
        encode_tesseract_png(image, normalize_rgb=normalizer, buffer_factory=BytesIO)
    assert saved == ([{"format": "PNG"}] if custom else
                     [{"format": "PNG", "compress_level": 1}])
