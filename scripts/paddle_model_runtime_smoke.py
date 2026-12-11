"""Real PaddleOCR CPU inference through the production shared OCR channel.

Uses a synthetic English fixture, downloads models through the configured
PaddleOCR provider on a cold cache, and fails explicitly on model/recognition
errors. No dictionary or user image is uploaded.
"""
from __future__ import annotations

import json
import re
import statistics
import time


def main() -> int:
    from PIL import Image, ImageDraw, ImageFont
    from picture_capture.models import AppSettings
    from picture_capture.ocr_channel import OcrChannelSession, clear_ocr_channel_paddle_engine_cache
    from picture_capture.quality.inference_performance import resolve_inference_policy

    settings = AppSettings()
    settings.ocr_engine = "paddleocr"
    settings.ocr_language = "eng"
    settings.paddle_language = "en"
    settings.paddle_use_textline_orientation = False
    policy = resolve_inference_policy()
    assert policy.device == "cpu", policy
    font = ImageFont.truetype("DejaVuSans.ttf", 72)
    expected = "Picture Capture 123"
    session = OcrChannelSession(settings)
    times = []
    try:
        started = time.perf_counter()
        engine = session.get_paddle_engine()
        init_seconds = time.perf_counter() - started
        with Image.new("RGB", (1100, 240), "white") as image:
            ImageDraw.Draw(image).text((55, 55), expected, font=font, fill="black")
            for _ in range(3):
                started = time.perf_counter()
                candidate = session.run_paddle_records(image)
                times.append(time.perf_counter() - started)
                assert not candidate.error, candidate.error
                assert candidate.records, "model returned no text geometry"
                normalized = re.sub(r"[^a-z0-9]", "", candidate.text.casefold())
                assert normalized == "picturecapture123", candidate.text
                for record in candidate.records:
                    x1, y1, x2, y2 = record.box
                    assert 0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height
                    assert 0 <= record.confidence <= 1
                assert session.get_paddle_engine() is engine, "model cache did not reuse predictor"
        print(json.dumps({
            "device": policy.device, "model_version": settings.paddle_ocr_version,
            "language": settings.paddle_language, "exact_recognitions": len(times),
            "initialization_seconds": round(init_seconds, 4),
            "first_inference_seconds": round(times[0], 4),
            "warm_inference_p50_seconds": round(statistics.median(times[1:]), 4),
            "predictor_reused": True,
        }, sort_keys=True), flush=True)
    finally:
        clear_ocr_channel_paddle_engine_cache()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
