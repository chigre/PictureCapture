"""Dedicated illustration settings task page; uses existing persisted AppSettings fields."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .schema import (
    ILLUSTRATION_APPEARANCE_FIELDS, ILLUSTRATION_CHECKS,
    ILLUSTRATION_DETECTION_FIELDS,
)

def build_illustration_settings_tab(dialog: object, tab: ttk.Frame) -> None:
    page = dialog._scrollable_settings_page(tab)
    dialog._settings_intro(
        page, "插图自动检测与标注",
        "识别阈值用于自动生成 PPP 插图区域；颜色、透明度、轮廓及标签仅改变画布显示。"
        "现有项目默认值保持不变，手工绘制的 PPP 区域不会因调整阈值而自动删除。",
    )
    detection_group = dialog._add_setting_group(
        page, "自动识别阈值与边界",
        ILLUSTRATION_DETECTION_FIELDS,
        intro="灰度阈值越高，允许较浅的墨迹；候选宽、高必须同时达到设定下限。"
              "尺寸单位为分析区域百分比或分析图像素（切换单位不自动换算数值）；墨迹占比越高筛选越保守。"
              "阈值修改后需重新运行“插图识别”才能改变已有自动区域。",
    )
    dimensions = ("illustration_detect_min_width", "illustration_detect_min_height")
    dimension_vars = {str(dialog.vars[name]) for name in dimensions}

    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    dimension_controls = [
        widget for widget in descendants(detection_group)
        if isinstance(widget, ttk.Spinbox) and str(widget.cget("textvariable")) in dimension_vars
    ]
    unit = dialog.vars["illustration_detect_size_unit"]
    unit_note = tk.StringVar()
    ttk.Label(page, textvariable=unit_note, justify="left", wraplength=520).pack(anchor="w", fill="x")

    def refresh_unit(*_args):
        selected = dialog.SETTING_CHOICES["illustration_detect_size_unit"].get(unit.get(), unit.get())
        percent = selected != "px"
        for control in dimension_controls:
            control.configure(to=100 if percent else 100000)
        unit_note.set("当前单位：分析区域的宽/高百分比（0–100%）。" if percent else
                      "当前单位：缩小后的分析图像素，不是原扫描图像素；单栏分析宽度通常不超过520px。")

    unit.trace_add("write", refresh_unit)
    refresh_unit()
    dialog._add_check_group(page, "插图与 Layout", ILLUSTRATION_CHECKS[:2])
    mask_status = tk.StringVar()
    ttk.Label(page, textvariable=mask_status, justify="left", wraplength=520).pack(anchor="w", fill="x")

    def refresh_mask(*_args):
        enabled = dialog.vars["layout_mask_illustrations"].get()
        existing = dialog.vars["layout_mask_illustrations_use_existing"].get()
        mask_status.set("白化关闭：保留PPP来源选择，不执行Layout插图白化。" if not enabled else
                        "白化开启：仅读取已有PPP，不重新识别。" if existing else
                        "白化开启：允许自动插图识别；手动精修仅在内存中处理。")

    for name in ("layout_mask_illustrations", "layout_mask_illustrations_use_existing"):
        dialog.vars[name].trace_add("write", refresh_mask)
    refresh_mask()
    dialog._add_setting_group(
        page, "插图区域、边框与标签",
        ILLUSTRATION_APPEARANCE_FIELDS,
        intro="颜色字段统一显示实色的选色按钮，旁边仍可手动输入 #RRGGBB；"
              "标签样式只影响标注，不修改 PPP 坐标。",
    )
    dialog._add_check_group(page, "标签显示与字形", ILLUSTRATION_CHECKS[2:])
