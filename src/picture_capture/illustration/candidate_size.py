"""Compute minimum connected-component dimensions for illustration detection."""
from __future__ import annotations

from ..models import AppSettings


def illustration_candidate_min_dimensions(
    settings: AppSettings, analysis_width: int, analysis_height: int
) -> tuple[int, int]:
    """Return minimum width and height in analysis pixels.

    Percentages are relative to the corresponding analysis-crop dimension.
    Pixel values refer to the analysis image, not the original source scan.
    """
    width = max(0.0, float(settings.illustration_detect_min_width))
    height = max(0.0, float(settings.illustration_detect_min_height))
    if str(settings.illustration_detect_size_unit).strip().lower() != "px":
        width *= max(0, analysis_width) / 100.0
        height *= max(0, analysis_height) / 100.0
    return max(0, round(width)), max(0, round(height))


ILLUSTRATION_INPUT_BOUNDS = {
    "illustration_detect_gray_threshold": (0, 255, True),
    "illustration_detect_parallel_workers": (0, 8, True),
    "illustration_detect_min_occupancy_percent": (0, 100, False),
    "illustration_detect_padding": (0, 5000, True),
    "illustration_detect_right_padding": (0, 5000, True),
}
ILLUSTRATION_SIZE_FIELDS = {
    "illustration_detect_size_unit", "illustration_detect_min_width",
    "illustration_detect_min_height",
}


def validate_illustration_edits(settings, edited_fields):
    """Check edited inputs using the effective merged unit, not stale widgets."""
    bounds = {key: limits for key, limits in ILLUSTRATION_INPUT_BOUNDS.items()
              if key in edited_fields}
    if ILLUSTRATION_SIZE_FIELDS.intersection(edited_fields):
        unit = str(settings.illustration_detect_size_unit).strip().lower()
        if unit not in {"%", "px"}:
            raise ValueError("插图候选尺寸单位必须为 % 或 px。")
        for key in ("illustration_detect_min_width", "illustration_detect_min_height"):
            bounds[key] = (0, 100 if unit == "%" else 100000, False)
    for key, (lower, upper, integer) in bounds.items():
        try:
            value = float(getattr(settings, key))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{key} 需要有效数字。") from exc
        if not lower <= value <= upper or (integer and not value.is_integer()):
            raise ValueError(f"{key} 必须在 {lower}–{upper} 之间"
                             + ("且为整数。" if integer else "。"))
