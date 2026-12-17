from __future__ import annotations

"""Page-adaptive speck analysis for the shared full-resolution analysis image.

The goal is not generic photographic denoising. Dictionary scans contain real
small punctuation, accents, thin rules and detached glyph parts that must remain.
We therefore profile the *whole page* first and only remove ink with unusually
weak local support relative to the page's observed sparse-ink distribution.
"""

from dataclasses import dataclass
import os
from typing import Any

import numpy as np

from .page_pixels import _box_sum as _box_sum
from .page_pixels import _iter_box_sums as _iter_box_sums


DENOISE_ENV = "PICTURE_CAPTURE_DENOISE_STRENGTH"
VALID_STRENGTHS = {"off", "weak", "auto", "strong"}


@dataclass(frozen=True, slots=True)
class DenoiseProfile:
    requested: str
    effective_scale: float
    ink_pixels: int
    sparse_ratio: float
    local5_limit: int
    local11_limit: int
    directional_limit: int
    near_text_limit: int
    candidate_pixels: int
    removed_pixels: int


def normalize_denoise_strength(value: object) -> str:
    text = str(value or "auto").strip().lower()
    aliases = {
        "关闭": "off",
        "关": "off",
        "off": "off",
        "none": "off",
        "弱": "weak",
        "weak": "weak",
        "low": "weak",
        "自动": "auto",
        "auto": "auto",
        "标准": "auto",
        "强": "strong",
        "strong": "strong",
        "high": "strong",
    }
    return aliases.get(text, "auto")


def resolve_denoise_strength(settings: Any | None = None) -> str:
    """Resolve the shared denoise mode.

    A future/project setting takes precedence when present. The environment
    fallback lets the main GUI change the mode without changing the large legacy
    settings model, and is inherited by spawned ordinary-drawing workers.
    """
    if settings is not None:
        if not bool(getattr(settings, "analysis_denoise_enabled", True)):
            return "off"
        configured = getattr(settings, "analysis_denoise_strength", None)
        if configured not in (None, ""):
            return normalize_denoise_strength(configured)
    return normalize_denoise_strength(os.environ.get(DENOISE_ENV, "auto"))


def _box_sums(
    mask: np.ndarray,
    radii: tuple[tuple[int, int], ...],
) -> tuple[np.ndarray, ...]:
    """Return several zero-padded local sums from one shared integral image."""
    return tuple(_iter_box_sums(mask, radii))


def _auto_scale(
    ink: np.ndarray, local5: np.ndarray, local11: np.ndarray, *, total: int | None = None,
) -> tuple[float, float]:
    if total is None:
        total = int(np.count_nonzero(ink))
    if total <= 0:
        return 1.0, 0.0

    # A page with many low-support ink pixels is objectively noisier than one
    # whose ink is mostly embedded in letter strokes. This ratio is invariant
    # to page size and substantially more transferable across scanner DPI than
    # an absolute component-area threshold.
    sparse = ink & (local5 <= 5) & (local11 <= 10)
    ratio = float(np.count_nonzero(sparse)) / float(total)
    if ratio >= 0.080:
        scale = 1.60
    elif ratio >= 0.045:
        scale = 1.40
    elif ratio >= 0.025:
        scale = 1.22
    elif ratio >= 0.012:
        scale = 1.08
    else:
        scale = 0.92
    return scale, ratio


def adaptive_speck_remove_mask(
    ink_mask: np.ndarray,
    *,
    strength: str = "auto",
) -> tuple[np.ndarray, DenoiseProfile]:
    """Return a mask of pixels to whiten plus whole-page noise diagnostics."""
    ink = np.asarray(ink_mask, dtype=bool)
    requested = normalize_denoise_strength(strength)
    # Count the original ink once for all early exits and diagnostics.
    ink_pixels = int(np.count_nonzero(ink))
    if ink_pixels == 0 or requested == "off":
        profile = DenoiseProfile(
            requested=requested,
            effective_scale=0.0 if requested == "off" else 1.0,
            ink_pixels=ink_pixels,
            sparse_ratio=0.0,
            local5_limit=0,
            local11_limit=0,
            directional_limit=0,
            near_text_limit=0,
            candidate_pixels=0,
            removed_pixels=0,
        )
        return np.zeros_like(ink, dtype=bool), profile

    counts = _iter_box_sums(
        ink,
        ((2, 2), (5, 5), (6, 0), (0, 6), (8, 8)),
        compact=True,
    )
    local5, local11 = next(counts), next(counts)
    auto_scale, sparse_ratio = _auto_scale(ink, local5, local11, total=ink_pixels)

    if requested == "weak":
        scale = max(0.65, auto_scale * 0.70)
    elif requested == "strong":
        scale = max(1.45, auto_scale * 1.35)
    else:
        scale = auto_scale

    # Thresholds intentionally remain bounded. Even on a very dirty page the
    # shared cleaner is only allowed to remove locally sparse structures; larger
    # blobs are left for component-aware line-start logic rather than erased.
    local5_limit = max(2, min(8, int(round(3.0 * scale))))
    local11_limit = max(3, min(15, int(round(5.0 * scale))))
    directional_limit = max(2, min(6, int(round(2.2 * scale))))

    # The first two windows are needed for the whole-page noise profile.
    # Consume subsequent windows one at a time instead of retaining five
    # full-page int32 count arrays until the function returns.
    candidate = ink & (local5 <= local5_limit)
    del local5
    candidate &= local11 <= local11_limit
    del local11
    # No later window can restore an excluded candidate. Avoid allocating
    # directional windows entirely for pages with no locally sparse ink.
    if np.any(candidate):
        candidate &= next(counts) <= directional_limit
        candidate &= next(counts) <= directional_limit
    candidate_pixels = int(np.count_nonzero(candidate))

    # Detached punctuation/diacritics close to a real word can look sparse in a
    # 5x5 or 11x11 window. Protect them when the wider 17x17 neighbourhood has
    # real nearby stroke support. The previous auto threshold of 22 erased small
    # detached marks only a few pixels from a stem; 12 still rejects isolated
    # scan dirt while retaining those legitimate glyph components. Strong mode
    # deliberately keeps a higher bar for users who explicitly request cleanup.
    near_text_limit = 10 if requested == "weak" else 12 if requested == "auto" else 18
    if candidate_pixels:
        candidate &= next(counts) < near_text_limit
    counts.close()
    remove = candidate

    profile = DenoiseProfile(
        requested=requested,
        effective_scale=float(scale),
        ink_pixels=ink_pixels,
        sparse_ratio=float(sparse_ratio),
        local5_limit=int(local5_limit),
        local11_limit=int(local11_limit),
        directional_limit=int(directional_limit),
        near_text_limit=int(near_text_limit),
        candidate_pixels=candidate_pixels,
        removed_pixels=int(np.count_nonzero(remove)) if candidate_pixels else 0,
    )
    return remove, profile
