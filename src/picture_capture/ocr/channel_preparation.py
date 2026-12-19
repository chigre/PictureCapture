"""Engine-input OCR preprocessing; old facade injects live pixel providers."""
from __future__ import annotations
from typing import TYPE_CHECKING

from . import band_preprocessing as _band_preprocessing
if TYPE_CHECKING:
    from PIL import Image
    import numpy as np
    from ..models import AppSettings

def paddle_language(settings: AppSettings) -> str:
    """Preserve the mature core's Paddle language/model resolution exactly."""

    configured = str(getattr(settings, "paddle_language", "") or "").strip()
    if configured:
        return configured
    mapping = {
        "eng": "en",
        "ita": "it",
        "spa": "es",
        "fra": "fr",
        "por": "pt",
        "deu": "de",
        "chi_sim": "ch",
        "chi_tra": "chinese_cht",
    }
    # Tesseract accepts composite packs such as spa+eng; Paddle expects one
    # language/model family. Prefer the first recognized component. A separate
    # tesseract_language setting must never alter Paddle model selection.
    raw_language = str(getattr(settings, "ocr_language", "") or "").strip()
    parts = [part.strip() for part in raw_language.split("+") if part.strip()]
    for part in parts:
        if part in mapping:
            return mapping[part]
    return mapping.get(raw_language, raw_language)

def otsu_threshold(gray: np.ndarray, *, np_module) -> int:
    """Historical channel entrypoint to the shared band threshold owner."""
    return _band_preprocessing.otsu_threshold(gray, np_module=np_module)

def prepare_ocr_input_impl(
    image: Image.Image,
    *,
    max_long_side: int = 2800,
    mode: str = "original",
    normalize_rgb_fn,
    image_ops,
    image_cls,
    np_module,
    otsu_fn,
) -> tuple[Image.Image, float]:
    """Prepare a Paddle crop and return source-to-input coordinate scale.

    This is the engine-level preprocessing formerly reached indirectly through
    ``paddle_headwords_core.run_paddle_band``. Keeping it in the shared channel
    preserves marker-only OCR behavior without importing the mature parser.
    """

    return _band_preprocessing.prepare_ocr_band(
        image, max_long_side=max_long_side, mode=mode,
        normalize_rgb_fn=normalize_rgb_fn, otsu_fn=otsu_fn,
        image_ops=image_ops, image_cls=image_cls, np_module=np_module,
    )
