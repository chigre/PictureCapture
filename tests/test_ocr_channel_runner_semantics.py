from __future__ import annotations

import os
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

from PIL import Image

from picture_capture.models import AppSettings
from picture_capture.ocr_channel import OcrChannelSession, normalize_paddle_result


def test_channel_paddle_preserves_crop_scaling_and_source_box_coordinates():
    seen: dict[str, object] = {}

    class Engine:
        def predict(self, image, **kwargs):
            seen["shape"] = tuple(image.shape)
            seen["kwargs"] = dict(kwargs)
            return [{
                "res": {
                    "rec_texts": ["Alpha"],
                    "rec_scores": [0.9],
                    "rec_boxes": [[10, 5, 50, 25]],
                }
            }]

    settings = AppSettings(
        paddle_max_input_side=256,
        paddle_preprocessing="grayscale",
    )
    session = OcrChannelSession(settings)

    result = session.run_paddle_records(
        Image.new("RGB", (512, 128), "white"),
        engine=Engine(),
    )

    assert result.error == ""
    assert seen["shape"] == (64, 256, 3)
    assert len(result.records) == 1
    assert result.records[0].text == "Alpha"
    assert result.records[0].confidence == 0.9
    assert result.records[0].box == (20, 10, 100, 50)
    assert result.metadata["input_scale"] == 0.5
    assert result.metadata["preprocessing"] == "grayscale"


def test_channel_paddle_result_normalization_preserves_polygon_fallback():
    records = normalize_paddle_result({
        "res": {
            "rec_texts": ["Alpha"],
            "rec_scores": [0.91],
            "rec_boxes": [],
            "rec_polys": [[[10, 5], [50, 5], [50, 25], [10, 25]]],
        }
    })

    assert len(records) == 1
    assert records[0].text == "Alpha"
    assert records[0].confidence == 0.91
    assert records[0].box == (10, 5, 50, 25)


def test_channel_paddle_engine_preserves_legacy_runtime_bootstrap(monkeypatch):
    import picture_capture.ocr_channel as channel

    events: list[str] = []

    layout_module = ModuleType("picture_capture.layout.detection")
    layout_module.clear_text_detection_cache = lambda: events.append(
        "clear_text_detection_cache"
    )
    monkeypatch.setitem(sys.modules, "picture_capture.layout.detection", layout_module)

    windows_module = ModuleType("picture_capture.runtime.windows_gpu")
    windows_module.configure_windows_nvidia_dlls = lambda: events.append(
        "configure_windows_nvidia_dlls"
    )
    monkeypatch.setitem(sys.modules, "picture_capture.runtime.windows_gpu", windows_module)

    paddle_module = ModuleType("paddleocr")

    class FakePaddleOCR:
        def __init__(self, **kwargs):
            events.append("PaddleOCR")
            self.kwargs = dict(kwargs)

    paddle_module.PaddleOCR = FakePaddleOCR
    monkeypatch.setitem(sys.modules, "paddleocr", paddle_module)
    from picture_capture.quality.inference_performance import InferencePolicy
    monkeypatch.setattr(
        channel, "resolve_inference_policy",
        lambda: InferencePolicy("cpu", "auto", 1, 2),
    )
    monkeypatch.setenv("FLAGS_enable_pir_api", "1")

    channel.clear_ocr_channel_paddle_engine_cache()
    settings = AppSettings(
        paddle_language="en",
        paddle_ocr_version="PP-OCRv5",
        paddle_use_textline_orientation=False,
    )

    engine = channel._create_paddle_engine(settings)
    cached = channel._create_paddle_engine(settings)

    assert cached is engine
    assert os.environ["FLAGS_enable_pir_api"] == "0"
    assert events == [
        "clear_text_detection_cache",
        "configure_windows_nvidia_dlls",
        "PaddleOCR",
    ]
    assert engine.kwargs["lang"] == "en"
    assert engine.kwargs["device"] == "cpu"
    assert engine.kwargs["ocr_version"] == "PP-OCRv5"
    assert engine.kwargs["enable_mkldnn"] is True
    assert engine.kwargs["cpu_threads"] == 2
    channel.clear_ocr_channel_paddle_engine_cache()



def test_windows_gpu_helper_rename_preserves_paddle_import_timing():
    root = Path(__file__).resolve().parents[1]
    package = root / "src" / "picture_capture"
    guard = (root / "scripts" / "architecture_guard.py").read_text(encoding="utf-8")
    verify = (root / "scripts" / "verify_ocr_environment.py").read_text(encoding="utf-8")
    install_doc = (root / "docs" / "ocr-install.md").read_text(encoding="utf-8")

    assert not (package / "windows_gpu_runtime.py").exists()
    assert not (package / "windows_gpu.py").exists()
    assert (package / "runtime/windows_gpu.py").exists()
    assert "windows_gpu_runtime.py" not in guard
    assert "picture_capture.runtime.windows_gpu import configure_windows_nvidia_dlls" in verify
    assert "src/picture_capture/runtime/windows_gpu.py" in install_doc

    cases = (
        ("ocr/paddle_engine_lifecycle.py", "from paddleocr import PaddleOCR"),
        ("preprocess/document_unwarping.py", "from paddleocr import DocPreprocessor"),
        ("layout/detector_legacy.py", "from paddleocr import TextDetection"),
    )
    helper_import = "from .runtime.windows_gpu import configure_windows_nvidia_dlls"
    helper_call = "configure_windows_nvidia_dlls()"
    for filename, paddle_import in cases:
        text = (package / filename).read_text(encoding="utf-8")
        expected_import = ("from ..runtime.windows_gpu import configure_windows_nvidia_dlls" if filename.startswith(("preprocess/", "layout/", "ocr/")) else helper_import)
        assert expected_import in text
        assert paddle_import in text
        assert text.index(expected_import) < text.index(helper_call) < text.index(paddle_import)
    channel = (package / "ocr_channel.py").read_text(encoding="utf-8")
    # Paddle import is lazy in the shared engine owner; public channel still
    # dispatches through the live cache/constructor hook without eager import.
    assert "from paddleocr import PaddleOCR" not in channel
    assert "_paddle_engine_lifecycle.create_paddle_engine_impl(" in channel
    assert "_paddle_engine_lifecycle.clear_cached_engines(" in channel
    core = (package / "ocr/headword_core_runtime.py").read_text(encoding="utf-8")
    assert "_paddle_engine_lifecycle.get_paddle_engine_impl(" in core

def test_legacy_boundary_bridge_no_longer_uses_core_paddle_runner_helpers():
    import picture_capture.ocr.channel_legacy as legacy

    source = Path(legacy.__file__).read_text(encoding="utf-8")
    assert "normalize_paddle_result" in source
    assert "prepare_ocr_input" in source
    assert "_legacy_core.extract_ocr_records" not in source
    assert "_legacy_core.prepare_ocr_band" not in source


def test_channel_tesseract_parses_tsv_by_header_name(monkeypatch):
    import picture_capture.ocr_channel as channel

    monkeypatch.setattr(channel, "find_tesseract", lambda executable: "/fake/tesseract")
    tsv = (
        "text\tconf\theight\twidth\ttop\tleft\tlevel\tword_num\tline_num\t"
        "par_num\tblock_num\tpage_num\n"
        "Alpha\t95\t10\t20\t5\t3\t5\t1\t1\t1\t1\t1\n"
    )
    seen: dict[str, object] = {}

    def fake_run(command, **kwargs):
        seen["command"] = list(command)
        seen["timeout"] = kwargs.get("timeout")
        return SimpleNamespace(
            returncode=0,
            stdout=tsv.encode("utf-8"),
            stderr=b"",
        )

    monkeypatch.setattr(channel.subprocess, "run", fake_run)
    settings = AppSettings(
        tesseract_language="spa",
        ocr_executable="tesseract",
    )
    session = OcrChannelSession(settings)

    result = session.run_tesseract_records(
        Image.new("RGB", (100, 40), "white"),
        7,
    )

    assert result.error == ""
    assert result.text == "Alpha"
    assert len(result.records) == 1
    assert result.records[0].confidence == 0.95
    assert result.records[0].box == (3, 5, 23, 15)
    assert result.metadata["psm"] == 7
    assert seen["timeout"] == 120
    assert seen["command"] == [
        "/fake/tesseract",
        "stdin",
        "stdout",
        "-l",
        "spa",
        "--psm",
        "7",
        "tsv",
    ]


def test_shared_binary_preprocessing_matches_historical_threshold_and_scale():
    import numpy as np
    from PIL import ImageOps
    from picture_capture.ocr import band_preprocessing, channel_preparation
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    from picture_capture.ocr_channel import prepare_ocr_input

    rng = np.random.default_rng(541)
    for mode in ("RGB", "RGBA", "L", "LA", "P", "1"):
        with Image.fromarray(rng.integers(0, 256, (301, 417, 4), dtype=np.uint8)) as rgba:
            with rgba.convert(mode) as image:
                if mode == "P":
                    image.info["transparency"] = 0
                exif = image.getexif()
                exif[274] = 6
                image.info["exif"] = exif.tobytes()
                before, info = image.tobytes(), image.info.copy()
                for preprocessing in ("original", "gray", "grayscale", "auto_contrast", "binary"):
                    with normalize_page_rgb(image) as normalized:
                        expected = normalized.copy()
                    if preprocessing != "original":
                        gray = ImageOps.grayscale(expected)
                        expected.close()
                        if preprocessing in ("auto_contrast", "binary"):
                            contrasted = ImageOps.autocontrast(gray)
                            gray.close()
                            gray = contrasted
                        if preprocessing == "binary":
                            array = np.asarray(gray)
                            threshold = band_preprocessing.otsu_threshold(array)
                            assert channel_preparation.otsu_threshold(array, np_module=np) == threshold
                            binary = Image.fromarray(np.where(array > threshold, 255, 0).astype(np.uint8), mode="L")
                            gray.close()
                            gray = binary
                        expected = gray.convert("RGB")
                        gray.close()
                    for limit in (256, 2800):
                        scale = min(1.0, limit / max(expected.size))
                        with expected.resize(
                            (max(1, round(expected.width * scale)), max(1, round(expected.height * scale))),
                            Image.Resampling.LANCZOS,
                        ) if scale < 1 else expected.copy() as reference:
                            actual, actual_scale = prepare_ocr_input(image, max_long_side=limit, mode=preprocessing)
                            with actual:
                                assert actual_scale == scale
                                assert actual.mode == reference.mode and actual.size == reference.size
                                assert actual.tobytes() == reference.tobytes()
                                assert actual.info == reference.info
                    expected.close()
                assert image.tobytes() == before and image.info == info


def test_binary_threshold_exhaustive_uint8_parity():
    import numpy as np
    from PIL import ImageOps
    from picture_capture.ocr.band_preprocessing import prepare_ocr_band

    ramp = np.arange(256, dtype=np.uint8).reshape(16, 16)
    with Image.fromarray(ramp).convert("RGB") as source:
        for threshold in range(256):
            result, scale = prepare_ocr_band(
                source, mode="binary", normalize_rgb_fn=lambda image: image.copy(),
                otsu_fn=lambda _: threshold,
            )
            with result:
                expected = np.where(ramp > threshold, 255, 0).astype(np.uint8)
                np.testing.assert_array_equal(np.asarray(result)[:, :, 0], expected)
                assert scale == 1.0


def test_grayscale_resize_before_rgb_matches_historical_rgb_resize():
    import numpy as np
    from picture_capture.ocr.band_preprocessing import prepare_ocr_band

    rng = np.random.default_rng(20261212)
    for width, height in ((1, 513), (513, 1), (301, 417), (417, 301), (256, 256), (800, 601)):
        with Image.fromarray(rng.integers(0, 256, (height, width), dtype=np.uint8)) as gray:
            gray.info["custom"] = "fixture"
            before = gray.tobytes(), gray.info.copy()
            for limit in (256, 2800):
                scale = min(1.0, limit / max(gray.size))
                size = max(1, round(width * scale)), max(1, round(height * scale))
                with gray.convert("RGB") as rgb:
                    with rgb.resize(size, Image.Resampling.LANCZOS) if scale < 1 else rgb.copy() as expected:
                        actual, actual_scale = prepare_ocr_band(
                            gray, max_long_side=limit, mode="grayscale",
                            normalize_rgb_fn=lambda image: image.convert("RGB"),
                            otsu_fn=lambda _: 180,
                        )
                        with actual:
                            assert actual_scale == scale
                            assert actual.size == expected.size and actual.mode == expected.mode
                            assert actual.tobytes() == expected.tobytes()
                            assert actual.info == expected.info
                assert (gray.tobytes(), gray.info) == before
