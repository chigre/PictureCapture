"""Shared edited-value checks for project controls owned by multiple UI surfaces.

The UI adapters stage edits independently, then call this common contract so
legacy values do not block unrelated changes and new invalid values are rejected.
"""
from __future__ import annotations

from ...profile.ocr_parameter_contract import validate_reviewed_input


def validate_shared_edited_settings(settings, edited_fields):
    """Check the existing common input contract only on explicit edits.

    Historical values are not migrated just because another control changed.
    Geometry-dependent validation and per-action OCR availability remain with
    their existing owners.
    """
    if "crop_parallel_workers" in edited_fields:
        if not 0 <= int(settings.crop_parallel_workers) <= 8:
            raise ValueError("切图并行进程数必须为 0–8；0 表示自动，1 表示串行。")
    if "paddle_band_width_ratio" in edited_fields:
        if not 1.0 <= float(settings.paddle_band_width_ratio) <= 100.0:
            raise ValueError("候选带宽比例必须在 1–100 之间；100 即原候选带宽。")
    if "paddle_max_input_side" in edited_fields:
        validate_reviewed_input("paddle_max_input_side", settings.paddle_max_input_side)
    if "paddle_preprocessing" in edited_fields:
        if str(settings.paddle_preprocessing) not in {
            "original", "grayscale", "auto_contrast", "binary",
        }:
            raise ValueError("OCR图像预处理必须为 original/grayscale/auto_contrast/binary 之一。")
    if "paddle_separator_roi_width_ratio" in edited_fields:
        if not 10.0 <= float(settings.paddle_separator_roi_width_ratio) <= 100.0:
            raise ValueError("Y精修横向分析范围必须在 10–100% 之间。")
    if "right_ratio" in edited_fields:
        if not 1 <= float(settings.right_ratio) <= 100:
            raise ValueError("横线显示长度必须在 1–100% 之间。")
