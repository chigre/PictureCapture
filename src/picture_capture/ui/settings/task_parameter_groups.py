"""Pure task grouping and edited-display input policy; no persisted schema changes."""
from __future__ import annotations

import math

NORMAL_SECTIONS = (
    ("分析图与墨迹阈值", ("analysis_denoise_strength", "analysis_threshold_mode",
                       "darkness_threshold", "dark_area_percent"), ()),
    ("普通画线：白带搜索与跳步", ("ordinary_right_divisor",
        "physical_row_projection_width_percent", "white_threshold_high",
        "white_threshold_low", "whitespace_adjustment", "upward_ratio",
        "row_step_multiplier", "analysis_left", "analysis_right"), ()),
    ("栏左跟踪（需开启跟随栏左缘）", ("column_track_radius",
        "column_track_block_height", "column_track_max_step"), ()),
)
OCR_SECTIONS = (
    ("OCR 输入与候选定位", ("paddle_max_input_side", "paddle_band_left_margin",
        "paddle_rec_score_threshold", "paddle_line_merge_y_ratio"),
        ("paddle_use_textline_orientation",)),
    ("词头结构与视觉证据", ("paddle_height_ratio", "paddle_boldness_ratio",
        "paddle_gap_ratio", "paddle_min_candidate_score", "paddle_pos_search_chars"),
        ("paddle_remove_syllable_separators", "paddle_peer_style_rescue")),
    ("页眉横线排除", ("paddle_header_search_height", "paddle_header_rule_ink_ratio",
        "paddle_header_rule_margin"), ("paddle_auto_header_rule",)),
    ("Tesseract 补漏与多引擎匹配", ("paddle_tesseract_psm",
        "paddle_alignment_y_tolerance_ratio", "paddle_alignment_min_similarity",
        "paddle_conflict_review_margin"), ("paddle_tesseract_rescue",
        "paddle_tesseract_auto_psm")),
    ("批量恢复、缓存与候选显示", (), ("ocr_resume_completed_pages",
        "ocr_cache_tesseract_raw", "ocr_lazy_tesseract_diagnostics",
        "paddle_show_candidate_checkboxes")),
)
DISPLAY_SECTIONS = (
    ("画布标记与栏线", ("marker_height", "headword_marker_opacity",
        "guide_width", "guide_opacity"), ()),
    ("主界面词条编辑框", ("main_entry_font_family", "main_entry_font_size",
        "main_entry_width_chars", "main_entry_x_ratio"),
        ("main_entry_font_bold", "main_entry_font_italic")),
    ("校对编辑框与图像", ("review_entry_font_family", "review_entry_font_size",
        "review_entry_vertical_padding", "review_single_cjk_line_height",
        "review_zoom_percent"), ("review_entry_font_bold", "review_entry_font_italic")),
    ("OCR辅助显示与参考词表", ("wordslist_path",),
        ("review_main_show_ocr_choices", "review_main_show_ocr_background")),
)


def partition_sections(fields, checks, sections):
    """Retain supplied controls, including unknown compatibility extensions."""
    fields, checks = tuple(fields), tuple(checks)
    seen_fields, seen_checks = set(), set()
    groups = []
    for title, names, keys in sections:
        selected = tuple(n for n in fields if n in names and n not in seen_fields)
        selected_checks = tuple(c for c in checks if c[1] in keys and c[1] not in seen_checks)
        seen_fields.update(selected)
        seen_checks.update(c[1] for c in selected_checks)
        if selected or selected_checks:
            groups.append((title, selected, selected_checks))
    rest = tuple(n for n in fields if n not in seen_fields)
    rest_checks = tuple(c for c in checks if c[1] not in seen_checks)
    if rest or rest_checks:
        groups.append(("其他兼容设置", rest, rest_checks))
    return groups


def validate_display_edits(values):
    """Reject explicit new inputs that the current form would silently clamp."""
    limits = {
        "main_entry_font_size": (5, None, True),
        "main_entry_width_chars": (4, None, True),
        "main_entry_x_ratio": (0, 1.25, False),
        "review_entry_font_size": (6, None, True),
        "review_entry_vertical_padding": (0, 30, True),
        "review_single_cjk_line_height": (0, 500, True),
        "review_zoom_percent": (0, 250, False),
    }
    for name, (low, high, integer) in limits.items():
        if name not in values:
            continue
        try:
            number = float(values[name].get())
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"{name} 必须为有效数字。") from exc
        if name == "review_zoom_percent":
            if not math.isfinite(number) or not (number == 0 or 20 <= number <= 250):
                raise ValueError("校对缩放须为0（自动适宽），或20–250%的手动比例。")
            continue
        if (not math.isfinite(number) or number < low or
                (high is not None and number > high) or
                (integer and not number.is_integer())):
            bound = f"{low}–{high}" if high is not None else f"至少{low}"
            raise ValueError(f"{name} 必须为{bound}的" + ("整数。" if integer else "数字。"))


def review_zoom_steps():
    """Spin arrows skip the invalid gap between auto and manual zoom."""
    return ("0", *(f"{i / 2:g}" for i in range(40, 501)))


def ordinary_dependency_notes(*, follow, scale, scale_count):
    return (
        ("栏左跟踪开启：三个跟踪参数参与相应跟踪路径。" if follow else
         "栏左跟踪关闭：三个跟踪参数保留，当前不启用栏左跟踪。") +
        "\n" +
        ("缩图估计关闭（项目配置）；环境变量可覆盖。"
         if not scale else
         f"缩图估计开启（项目配置）：允许 {scale_count} 项采用缩图结果；"
         "实际比例依图像尺寸、变换及环境覆盖而定。")
    )


def ocr_dependency_notes(*, header, compare, rescue, auto_psm, vertical):
    notes = ["页眉横线排除开启。" if header else
             "页眉横线排除关闭：三项页眉参数保留，不参与该检测。"]
    if not (compare or rescue):
        notes.append("未明确启用 Tesseract 对照或补漏；其画线 PSM 设置保留。")
    elif vertical:
        notes.append("竖排 OCR 画线的 Tesseract 使用 PSM 5，覆盖自动与固定 PSM。")
    elif auto_psm:
        notes.append("Tesseract 自动 PSM 开启：画线使用 4/6，固定 PSM 不参与该选择。")
    else:
        notes.append("横排 Tesseract 画线使用固定 PSM（至少3）。")
    return "\n".join(notes)
