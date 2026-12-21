"""UI parameter contracts shared by the OCR settings entrypoints."""

OCR_BACKEND_FIELDS = (
    "paddle_language", "tesseract_language",
    "paddle_tesseract_psm", "paddle_use_textline_orientation",
)


def validate_separator_safety_px(value):
    """Match the Settings Center's existing spinner range, without clamping."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Y精修安全留白必须为0–1000的整数（原图px）。") from exc
    if not 0 <= number <= 1000 or not number.is_integer():
        raise ValueError("Y精修安全留白必须为0–1000的整数（原图px）。")
    return int(number)


def retained_backend_overrides(previous, current):
    """Retain configured backends on an unrelated edit of an existing Profile.

    A new Profile or changed language/orientation uses the usual mapping.
    Lens is deliberately excluded because it follows the headword language.
    """
    if (not getattr(previous, "profile_setup_version", 0)
            or previous.ocr_language != current.ocr_language
            or previous.layout_writing_mode != current.layout_writing_mode
            or previous.layout_text_direction != current.layout_text_direction):
        return {}
    return {name: getattr(previous, name) for name in OCR_BACKEND_FIELDS
            if hasattr(previous, name)}
