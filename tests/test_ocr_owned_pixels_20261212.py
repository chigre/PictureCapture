"""Native pixel ownership: close temporary buffers even on engine failure."""
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture.geometry.page_runtime_context import page_geometry_context
from picture_capture.models import AppSettings, Entry
from picture_capture.ocr.legacy_entry_text_reading import ocr_entries_impl


@pytest.mark.parametrize("failure", ["settings", "geometry"])
def test_failed_page_context_releases_only_owned_pixels(failure):
    caller = Image.new("RGB", (40, 50))
    source = caller.copy()
    analysis = caller.copy()
    def resolve(*args):
        if failure == "settings":
            raise RuntimeError("failed settings")
        return AppSettings()
    def geometry(*args):
        raise RuntimeError("failed geometry")
    with pytest.raises(RuntimeError):
        page_geometry_context(caller, AppSettings(), deps={
            "normalize_page_rgb": lambda image: source,
            "effective_page_settings": resolve,
            "page_template_analysis_image": lambda *args: analysis,
            "derive_geometry": geometry,
        })
    with pytest.raises(ValueError):
        source.getpixel((0, 0))
    if failure == "geometry":
        with pytest.raises(ValueError):
            analysis.getpixel((0, 0))
    assert caller.getpixel((0, 0)) == (0, 0, 0)
    analysis.close()
    caller.close()


@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("fail_ocr", [False, True])
def test_entry_ocr_releases_crops_and_owned_page_without_closing_caller(alias, fail_ocr):
    caller = Image.new("RGB", (40, 50))
    source = caller if alias else caller.copy()
    analysis = caller.copy()
    settings = AppSettings(ocr_engine="tesseract", ocr_replace=False)
    crops = []
    def recognize(crop, *args, **kwargs):
        crops.append(crop)
        assert crop.getpixel((0, 0)) == (0, 0, 0)
        with pytest.raises(ValueError):
            analysis.getpixel((0, 0))
        if fail_ocr:
            raise RuntimeError("engine failed")
        return "word"
    deps = {
        "_page_geometry_context": lambda *args: (source, settings, analysis, object()),
        "sort_entries_reading_order": lambda entries, *args: entries,
        "line_box": lambda *args: (0, 0, 10, 10),
        "run_tesseract": recognize,
        "resolved_tesseract_language": lambda *args: "eng",
        "process_ocr_text": lambda *args: "word",
    }
    entries = [Entry("", 1, 1)]
    if fail_ocr:
        with pytest.raises(RuntimeError):
            ocr_entries_impl(caller, entries, settings, [], deps=deps)
    else:
        assert ocr_entries_impl(caller, entries, settings, [], deps=deps) == ["word"]
    assert len(crops) == 1
    with pytest.raises(ValueError):
        crops[0].getpixel((0, 0))
    if not alias:
        with pytest.raises(ValueError):
            source.getpixel((0, 0))
    assert caller.getpixel((0, 0)) == (0, 0, 0)
    caller.close()


@pytest.mark.parametrize("dtype", ["uint8", "int16", "float32"])
@pytest.mark.parametrize("layout", ["contiguous", "strided"])
def test_otsu_uint8_copy_elision_preserves_threshold(dtype, layout):
    import numpy as np
    from picture_capture.ocr.band_preprocessing import otsu_threshold

    gray = np.random.default_rng(541).integers(0, 256, (32, 50), dtype=np.uint8).astype(dtype)
    if layout == "strided":
        gray = gray[:, ::2]
    before = gray.copy()

    class LegacyArray(np.ndarray):
        def astype(self, dtype, *args, **kwargs):
            kwargs["copy"] = True
            return super().astype(dtype, *args, **kwargs)

    expected = otsu_threshold(gray.view(LegacyArray))
    assert otsu_threshold(gray) == expected
    np.testing.assert_array_equal(gray, before)


@pytest.mark.parametrize("mode", ["original", "gray", "auto_contrast", "binary"])
@pytest.mark.parametrize("alias", [False, True])
def test_band_preparation_releases_superseded_private_buffers(mode, alias):
    import numpy as np
    from PIL import ImageOps
    from picture_capture.ocr.band_preprocessing import prepare_ocr_band, otsu_threshold

    with Image.fromarray(np.random.default_rng(541).integers(
            0, 256, (400, 300, 3), dtype=np.uint8)) as band:
        before = band.tobytes()
        owned = []
        def normalize(source):
            result = source if alias else source.copy()
            if result is not source:
                owned.append(result)
            return result

        def grayscale(source):
            result = ImageOps.grayscale(source)
            owned.append(result)
            return result

        def autocontrast(source):
            result = ImageOps.autocontrast(source)
            owned.append(result)
            return result

        reference = band.copy()
        try:
            if mode != "original":
                gray = ImageOps.grayscale(reference)
                reference.close()
                reference = gray
                if mode in {"auto_contrast", "binary"}:
                    gray = ImageOps.autocontrast(reference)
                    reference.close()
                    reference = gray
                if mode == "binary":
                    array = np.asarray(reference)
                    binary = (array > otsu_threshold(array)).astype(np.uint8) * 255
                    reference.close()
                    reference = Image.fromarray(binary)
            resized = reference.resize((192, 256), Image.Resampling.LANCZOS)
            reference.close()
            reference = resized.convert("RGB")
            resized.close()
            result, scale = prepare_ocr_band(
                band, mode=mode, max_long_side=256, normalize_rgb_fn=normalize,
                otsu_fn=otsu_threshold, image_ops=SimpleNamespace(
                    grayscale=grayscale, autocontrast=autocontrast))
            try:
                assert scale == 0.64 and result.tobytes() == reference.tobytes()
                for item in owned:
                    if item is not result:
                        with pytest.raises(ValueError):
                            item.getpixel((0, 0))
                assert band.tobytes() == before
            finally:
                result.close()
        finally:
            reference.close()


def test_band_preparation_threshold_failure_releases_private_buffers():
    from PIL import ImageOps
    from picture_capture.ocr.band_preprocessing import prepare_ocr_band

    owned = []
    with Image.new("RGB", (32, 48)) as band:
        def normalize(source):
            result = source.copy()
            owned.append(result)
            return result
        def gray(source):
            result = ImageOps.grayscale(source)
            owned.append(result)
            return result
        def contrast(source):
            result = ImageOps.autocontrast(source)
            owned.append(result)
            return result
        def fail(array):
            raise RuntimeError("threshold failure")

        with pytest.raises(RuntimeError, match="threshold failure"):
            prepare_ocr_band(band, mode="binary", normalize_rgb_fn=normalize,
                             otsu_fn=fail, image_ops=SimpleNamespace(
                                 grayscale=gray, autocontrast=contrast))
        assert len(owned) == 3
        for item in owned:
            with pytest.raises(ValueError):
                item.getpixel((0, 0))
        assert band.getpixel((0, 0)) == (0, 0, 0)


@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("fail_save", [False, True])
def test_shared_tesseract_encoder_releases_buffer_and_only_private_pixels(alias, fail_save, monkeypatch):
    from io import BytesIO
    from picture_capture.ocr.tesseract_subprocess import encode_tesseract_png

    caller = Image.new("RGB", (20, 30), (17, 23, 41))
    normalized = caller if alias else caller.copy()
    expected_buffer = BytesIO()
    caller.save(expected_buffer, format="PNG")
    expected = expected_buffer.getvalue()
    expected_buffer.close()
    buffer = BytesIO()
    try:
        if fail_save:
            def broken(*args, **kwargs):
                raise OSError("encoder failure")
            monkeypatch.setattr(normalized, "save", broken)
            with pytest.raises(OSError, match="encoder failure"):
                encode_tesseract_png(caller, normalize_rgb=lambda _: normalized,
                                     buffer_factory=lambda: buffer)
        else:
            assert encode_tesseract_png(caller, normalize_rgb=lambda _: normalized,
                                        buffer_factory=lambda: buffer) == expected
        assert buffer.closed
        assert caller.getpixel((0, 0)) == (17, 23, 41)
        if not alias:
            with pytest.raises(ValueError):
                normalized.getpixel((0, 0))
    finally:
        caller.close()
        if not alias:
            normalized.close()
