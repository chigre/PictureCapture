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
