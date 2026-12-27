"""Project Profile fields and automatic layout policy in the compact Layout menu.

The menu edits the same AppSettings fields as Project Profile. Geometry uses
the existing quick_vars/quick_pixel_vars percent-to-pixel synchronization.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

from .compact_ordinary_evidence_menu import build_ordinary_visual_evidence
from .compact_profile_persistence import profile_changes_allowed
from .widgets.event_aliases import bind_event_aliases
from .layout_visualization_ui_v3 import denoise_strength_label_var, _DENOISE_LABEL_TO_VALUE

from picture_capture.profile.indent_ui import (
    INDENT_TYPE_CHOICES, apply_indent_type_label, indent_type_label,
)
from picture_capture.profile.semantics import (
    READING_LABELS, apply_reading_choice, reading_choice_from_settings,
)
from picture_capture.profile.setup import (
    HEADER_LABEL_TO_VALUE, FOOTER_LABEL_TO_VALUE, SIDE_LABEL_TO_VALUE,
)

# Dict keys are the true, persisted Project Profile fields, not display aliases.
PROFILE_TEXT_FIELDS = (
    ("词典全称", "dictionary_full_name"),
    ("词典简称(字母)", "dictionary_abbreviation"),
    ("ISBN", "dictionary_isbn"),
    ("正文页码", "dictionary_body_page_range"),
)

LAYOUT_ROWS = (
    ("正文栏数:", "columns", "ordinary_auto_columns"),
    ("正文起始Y:", "start_y", "ordinary_auto_start_y"),
    ("首栏X:", "manual_x", "ordinary_auto_manual_x"),
    ("单栏宽:", "column_width", "ordinary_auto_column_width"),
    ("栏间空:", "gutter", "ordinary_auto_gutter"),
    ("典型单行字高:", "character_height", "ordinary_auto_character_height"),
    ("典型行间空白:", "row_padding", "ordinary_auto_row_padding"),
    ("正文缩进:", "body_indent", None),
    ("微调判据:", "horizontal_tolerance", None),
)

PROFILE_TEMPLATE_FIELDS = (
    ("页眉:", "profile_header_mode", HEADER_LABEL_TO_VALUE),
    ("页尾:", "profile_footer_mode", FOOTER_LABEL_TO_VALUE),
    ("页边内容:", "profile_side_content_mode", SIDE_LABEL_TO_VALUE),
)
PROFILE_PERCENT_FIELDS = (
    ("排除高度%", "profile_header_percent", 35.0),
    ("排除高度%", "profile_footer_percent", 35.0),
    ("固定页边宽度%", "profile_side_percent", 30.0),
    ("A页排除宽度%", "profile_side_percent_a", 30.0),
    ("B页排除宽度%", "profile_side_percent_b", 30.0),
)

# Compact-menu help is kept as a literal registry so both the UI and
# the settings audit use the same dependency/activation explanations.
COMPACT_FIELD_HELP = {
    "layout_scale_enabled": (
        "开启后按原图最长边选择临时缩图；只有下方勾选的字段才允许采用缩图估计。"
        "关闭时下方选项会禁用，但保留原勾选状态；实验结果应以同批页面的 PDIC 对照验证。"
    ),
    "ordinary_auto_layout": (
        "开启后，每页普通画线及精修画线只对下方勾选字段临时采用检测结果，不写回项目基准。"
        "关闭时下方自动更新复选项会禁用，但原勾选状态保留。"
    ),
    "columns": (
        "仅在开启“使用自动版面参数”且勾选对应复选框时，当前页才临时采用检测栏数；"
        "关闭总开关时此项禁用并保留勾选状态，不会写回项目基准。"
    ),
    "start_y": (
        "仅在开启“使用自动版面参数”且勾选对应复选框时，当前页才临时采用检测正文起始Y；"
        "关闭总开关时此项禁用并保留勾选状态，不会写回项目基准。"
    ),
    "manual_x": (
        "仅在开启“使用自动版面参数”且勾选对应复选框时，当前页才临时采用检测首栏X；"
        "关闭总开关时此项禁用并保留勾选状态，不会写回项目基准。"
    ),
    "column_width": (
        "仅在开启“使用自动版面参数”且勾选对应复选框时，当前页才临时采用检测单栏宽；"
        "关闭总开关时此项禁用并保留勾选状态，不会写回项目基准。"
    ),
    "gutter": (
        "仅在开启“使用自动版面参数”且勾选对应复选框时，当前页才临时采用检测栏间空；"
        "关闭总开关时此项禁用并保留勾选状态，不会写回项目基准。"
    ),
    "character_height": (
        "仅在开启“使用自动版面参数”且勾选对应复选框时，当前页才临时采用检测典型单行字高；"
        "关闭总开关时此项禁用并保留勾选状态，不会写回项目基准。"
    ),
    "row_padding": (
        "仅在开启“使用自动版面参数”且勾选对应复选框时，当前页才临时采用检测典型行间空白；"
        "关闭总开关时此项禁用并保留勾选状态，不会写回项目基准。"
    ),
    "body_indent": (
        "此参数目前没有逐页自动更新策略；左侧占位复选框固定禁用，仍使用项目基准值。"
    ),
    "horizontal_tolerance": (
        "此参数目前没有逐页自动更新策略；左侧占位复选框固定禁用，仍使用项目基准值。"
    ),
    "profile_header_mode": (
        "选择页眉模式；只有选择“有页眉，排除固定区域”时，页眉排除高度百分比才参与页面模板计算。"
    ),
    "profile_footer_mode": (
        "选择页尾模式；只有选择“有页尾，排除固定区域”时，页尾排除高度百分比才参与页面模板计算。"
    ),
    "profile_side_content_mode": (
        "选择页边内容布局模式；左侧固定/右侧固定使用固定页边宽度，A/B页外侧交替或内侧交替使用A/B排除宽度。"
    ),
    "profile_header_percent": (
        "仅当页眉模式选择“有页眉，排除固定区域”时可编辑；自动或无页眉模式下此值保留，但不参与页面模板计算。"
    ),
    "profile_footer_percent": (
        "仅当页尾模式选择“有页尾，排除固定区域”时可编辑；自动或无页尾模式下此值保留，但不参与页面模板计算。"
    ),
    "profile_side_percent": (
        "仅当页边内容模式选择“左侧固定”或“右侧固定”时可编辑；其他模式下保留该值但不参与当前页面模板。"
    ),
    "profile_side_percent_a": (
        "仅当页边内容模式选择“A/B 页外侧交替”或“A/B 页内侧交替”时可编辑；其他模式下保留该值但不参与当前页面模板。"
    ),
    "profile_side_percent_b": (
        "仅当页边内容模式选择“A/B 页外侧交替”或“A/B 页内侧交替”时可编辑；其他模式下保留该值但不参与当前页面模板。"
    ),
    "profile_first_page_variant": (
        "仅当页面配对模式为 A/B 交替（alternate）时可编辑；其他模式下此值保留，但不参与页面模板选择。"
    ),
}

def _profile_percent_text(value: float) -> str:
    """Round-trip the stored Profile percentage without display quantization."""
    return str(float(value)).removesuffix(".0")


def _divider(panel: ttk.Frame) -> None:
    ttk.Separator(panel, orient="horizontal").pack(fill="x", pady=(6, 5))


def build_layout_profile_menu(app: Any, parent: tk.Misc) -> ttk.Frame:
    panel = ttk.Frame(parent, padding=(4, 3, 4, 6))
    profile_vars: dict[str, tk.StringVar] = {}
    profile_labels: dict[str, ttk.Label] = {}
    displayed_inputs: dict[str, str] = {}
    profile_buttons: dict[str, ttk.Widget] = {}
    auto_buttons: list[ttk.Checkbutton] = []
    ui_syncing = False
    layout_container = panel

    def row() -> ttk.Frame:
        result = ttk.Frame(layout_container)
        result.pack(fill="x", pady=(2, 2))
        return result

    def caption(frame: ttk.Frame, value: str, width: int = 15) -> ttk.Label:
        widget = ttk.Label(frame, text=value, width=width, anchor="w")
        widget.pack(side="left", padx=0, pady=0)
        return widget

    def text_field(name: str, title: str) -> None:
        frame = row()
        caption(frame, title, 15)
        variable = tk.StringVar(value=str(getattr(app.settings, name, "")))
        profile_vars[name] = variable
        entry = ttk.Entry(frame, textvariable=variable)
        entry.pack(side="left", fill="x", expand=True, padx=0, pady=0)
        bind_event_aliases(entry, ("<Return>", "<FocusOut>"),
                           lambda _e, key=name: save_field(key))

    def save_field(name: str) -> None:
        if ui_syncing:
            return
        if not profile_changes_allowed(app):
            refresh()
            return
        raw = profile_vars[name].get().strip()
        # Compare against the value actually displayed, not just live storage.
        # A stale unchanged entry must never overwrite a newer external edit.
        if raw == displayed_inputs.get(name):
            return
        if name in {field for _title, field, _limit in PROFILE_PERCENT_FIELDS}:
            try:
                val = float(raw)
            except (TypeError, ValueError):
                app.status_var.set(f"{name}：请输入有效百分比")
                return
            limit = dict((n, bound) for _, n, bound in PROFILE_PERCENT_FIELDS)[name]
            if not 0 <= val <= limit:
                app.status_var.set(f"{name}：需要在 0–{limit:g}% 范围")
                return
            # Focus-out without an edit must not publish a new template or
            # promote its setup version. Preserve the exact stored percentage.
            if val == float(getattr(app.settings, name)):
                return
            setattr(app.settings, name, val)
        elif name == "layout_reading_label":
            selected = next(
                (key for key, label in READING_LABELS.items() if label == raw), None
            )
            if selected is None or selected == reading_choice_from_settings(app.settings):
                return
            apply_reading_choice(app.settings, selected)
        elif name == "profile_indent_label":
            if raw not in INDENT_TYPE_CHOICES or raw == indent_type_label(app.settings):
                return
            apply_indent_type_label(app.settings, raw)
        elif name in {"profile_header_mode", "profile_footer_mode", "profile_side_content_mode"}:
            labels = next(mapping for _, field, mapping in PROFILE_TEMPLATE_FIELDS if field == name)
            selected = labels.get(raw)
            if selected is None or selected == getattr(app.settings, name):
                return
            setattr(app.settings, name, selected)
            if name == "profile_side_content_mode":
                app.settings.profile_page_pair_mode = (
                    "alternate" if selected in {"outer", "inner"} else "same"
                )
        elif name == "profile_first_page_variant":
            if raw not in {"A", "B"} or raw == app.settings.profile_first_page_variant:
                return
            app.settings.profile_first_page_variant = raw
        else:
            if raw == str(getattr(app.settings, name, "")):
                return
            setattr(app.settings, name, raw)

        # Geometry and body-page selection affect representative-page evidence;
        # descriptive dictionary metadata alone does not.
        if name not in {"dictionary_full_name", "dictionary_abbreviation", "dictionary_isbn"}:
            app.settings.profile_last_validated_pages = []
        if name not in {"dictionary_full_name", "dictionary_abbreviation",
                        "dictionary_isbn", "dictionary_body_page_range"}:
            app.settings.profile_setup_version = max(
                1, int(getattr(app.settings, "profile_setup_version", 0) or 0),
            )
        if app.project is not None:
            app.save_settings()
        displayed_inputs[name] = raw
        if name in {
            "layout_reading_label", "profile_indent_label",
            "profile_header_mode", "profile_header_percent",
            "profile_footer_mode", "profile_footer_percent",
            "profile_side_content_mode", "profile_side_percent",
            "profile_side_percent_a", "profile_side_percent_b",
            "profile_first_page_variant",
        }:
            app.sync_quick_settings()
            app.redraw()
        refresh_enabled()

    def choice(name: str, title: str, values: tuple[str, ...]) -> None:
        frame = row()
        label_widget = caption(frame, title, 15)
        profile_labels[name] = label_widget
        if name in COMPACT_FIELD_HELP:
            app._attach_tooltip(label_widget, COMPACT_FIELD_HELP[name])
        variable = tk.StringVar()
        profile_vars[name] = variable
        combo = ttk.Combobox(
            frame, textvariable=variable, values=values, state="readonly",
        )
        combo.pack(side="left", fill="x", expand=True, padx=0, pady=0)
        combo.bind("<<ComboboxSelected>>", lambda _e, key=name: save_field(key))
        profile_buttons[name] = combo

    # Keep low-frequency metadata accessible without consuming the primary
    # layout controls' vertical space. These are the original Profile keys.
    metadata_group = ttk.Frame(panel)
    metadata_group.pack(fill="x", pady=(0, 3))
    metadata_body = ttk.Frame(metadata_group)
    metadata_open = tk.BooleanVar(value=False)
    def toggle_metadata():
        if metadata_open.get():
            metadata_body.pack(fill="x")
        else:
            metadata_body.pack_forget()
    ttk.Checkbutton(
        metadata_group, text="词典资料（展开编辑）",
        variable=metadata_open, command=toggle_metadata,
    ).pack(anchor="w")
    layout_container = metadata_body
    for title, key in PROFILE_TEXT_FIELDS:
        text_field(key, title)
    layout_container = panel
    # Independent family selector. Ordinary settings are preserved but hidden
    # for spatial pages; mixed mode uses exact filename overrides.
    from .illustrated_profile_menu import (
        build_illustrated_profile_controls, build_layout_kind_control,
    )
    from ..illustration.profile import effective_page_kind

    ordinary_host = ttk.Frame(panel)
    illustrated_host = ttk.Frame(panel)
    def refresh_visibility() -> None:
        if effective_page_kind(app.settings, getattr(app, "current_page", None)) == "illustrated":
            ordinary_host.pack_forget()
            illustrated_host.pack(fill="x", padx=2, pady=3)
        else:
            illustrated_host.pack_forget()
            ordinary_host.pack(fill="x", padx=2, pady=3)

    kind_refresh = build_layout_kind_control(app, panel, refresh_visibility)
    layout_container = ordinary_host
    choice("layout_reading_label", "阅读方式", tuple(READING_LABELS.values()))
    choice("profile_indent_label", "缩进版式", INDENT_TYPE_CHOICES)
    _divider(ordinary_host)

    master = app.quick_bool_vars.get("ordinary_auto_layout")
    if master is None:
        master = tk.BooleanVar(value=bool(app.settings.ordinary_auto_layout))
        app.quick_bool_vars["ordinary_auto_layout"] = master

    def refresh_enabled() -> None:
        state = "normal" if bool(master.get()) else "disabled"
        for widget in auto_buttons:
            widget.configure(state=state)
        modes = {
            "profile_header_percent": (
                app.settings.profile_header_mode == "present"
            ),
            "profile_footer_percent": (
                app.settings.profile_footer_mode == "present"
            ),
            "profile_side_percent": (
                app.settings.profile_side_content_mode in {"left", "right"}
            ),
            "profile_side_percent_a": (
                app.settings.profile_side_content_mode in {"outer", "inner"}
            ),
            "profile_side_percent_b": (
                app.settings.profile_side_content_mode in {"outer", "inner"}
            ),
        }
        for name, enabled in modes.items():
            widget = profile_buttons.get(name)
            if widget is not None:
                widget.configure(state="normal" if enabled else "disabled")
        first = profile_buttons.get("profile_first_page_variant")
        if first is not None:
            first.configure(state="readonly" if app.settings.profile_page_pair_mode == "alternate"
                            else "disabled")

    # Keep experimental analysis controls in an optional group. The normal
    # per-page geometry controls remain visible and unchanged.
    analysis_group = ttk.Frame(ordinary_host)
    analysis_group.pack(fill="x", pady=(0, 3))
    analysis_body = ttk.Frame(analysis_group)
    analysis_open = tk.BooleanVar(value=False)
    def toggle_analysis():
        if analysis_open.get():
            analysis_body.pack(fill="x")
        else:
            analysis_body.pack_forget()
    ttk.Checkbutton(
        analysis_group, text="分析图与缩图（高级）",
        variable=analysis_open, command=toggle_analysis,
    ).pack(anchor="w")
    layout_container = analysis_body
    denoise_row = row()
    for label, name in (
        ("共享分析图去噪", "analysis_denoise_enabled"),
        ("Layout专用去噪", "layout_denoise_enabled"),
    ):
        variable = app.quick_bool_vars.get(name)
        if variable is None:
            variable = tk.BooleanVar(value=bool(getattr(app.settings, name, True)))
            app.quick_bool_vars[name] = variable
        ttk.Checkbutton(
            denoise_row, text=label, variable=variable,
            command=app._quick_parameter_changed,
        ).pack(side="left", padx=(0, 9))
    strength_row = row()
    caption(strength_row, "共享去噪强度：")
    strength = ttk.Combobox(
        strength_row, textvariable=denoise_strength_label_var(app),
        values=tuple(_DENOISE_LABEL_TO_VALUE), state="readonly", width=7,
    )
    strength.pack(side="left")
    denoise_master = app.quick_bool_vars["analysis_denoise_enabled"]
    def refresh_strength(*_args):
        strength.configure(state="readonly" if denoise_master.get() else "disabled")
    denoise_master.trace_add("write", refresh_strength)
    refresh_strength()
    app._attach_tooltip(strength, "项目级共享分析图强度；关闭总开关时保留选择但不生效。Layout专用去噪独立。")
    scale_row = row()
    for label, name in (
        ("按图片大小缩图(实验)", "layout_scale_enabled"),
    ):
        variable = app.quick_bool_vars.get(name)
        if variable is None:
            variable = tk.BooleanVar(value=bool(getattr(app.settings, name, False)))
            app.quick_bool_vars[name] = variable
        scale_master_check = ttk.Checkbutton(
            scale_row, text=label, variable=variable,
            command=app._quick_parameter_changed,
        )
        scale_master_check.pack(side="left")
        app._attach_tooltip(
            scale_master_check, COMPACT_FIELD_HELP["layout_scale_enabled"],
        )
    # Fine-grained approval for the temporary reduced-image estimate.
    scaled_fields = (
        ("分栏数", "layout_scale_columns"),
        ("栏宽", "layout_scale_column_width"),
        ("栏距", "layout_scale_gutter"),
        ("起始Y", "layout_scale_start_y"),
        ("首栏X", "layout_scale_manual_x"),
        ("字高", "layout_scale_character_height"),
        ("行间空", "layout_scale_row_padding"),
    )
    scale_widgets = []
    for start, stop in ((0, 4), (4, 7)):
        field_row = row()
        for title, name in scaled_fields[start:stop]:
            variable = app.quick_bool_vars.get(name)
            if variable is None:
                variable = tk.BooleanVar(value=bool(getattr(app.settings, name, False)))
                app.quick_bool_vars[name] = variable
            checkbox = ttk.Checkbutton(
                field_row, text=title, variable=variable,
                command=app._quick_parameter_changed,
            )
            checkbox.pack(side="left", padx=(0, 5))
            scale_widgets.append(checkbox)
    scale_master = app.quick_bool_vars["layout_scale_enabled"]
    def refresh_scale_widgets(*_args):
        state = "normal" if scale_master.get() else "disabled"
        for widget in scale_widgets:
            widget.configure(state=state)
    scale_master.trace_add("write", refresh_scale_widgets)
    refresh_scale_widgets()
    ttk.Label(
        analysis_body,
        text="下方7项仅在开启“按图片大小缩图（实验）”时可选；关闭时保留勾选状态，但不参与本次估计。",
        foreground="#6b7280", justify="left", wraplength=250,
    ).pack(fill="x", pady=(1, 4))
    layout_container = ordinary_host

    auto_row = row()
    auto_master_check = ttk.Checkbutton(
        auto_row, text="使用自动版面参数", variable=master,
        command=lambda: (app._quick_parameter_changed(), refresh_enabled()),
    )
    auto_master_check.pack(side="left", padx=0, pady=(0, 2))
    app._attach_tooltip(
        auto_master_check, COMPACT_FIELD_HELP["ordinary_auto_layout"],
    )
    # Existing manual detector: it works on the selected page range and writes
    # the seven supported layout fields back to the shared settings/quick vars.
    # This action is independent of the per-page automatic drawing switches.
    detect_button = ttk.Button(
        auto_row, text="自动检测", command=app.detect_layout_current,
        style="PC.Compact.TButton",
    )
    detect_button.pack(side="left", padx=(5, 0), pady=(0, 2))
    app._attach_tooltip(
        detect_button,
        "按页面列表所选范围检测并填充：正文栏数、正文起始Y、首栏X、单栏宽、"
        "栏间空、典型单行字高、典型行间空白。多页取稳健中位数；"
        "正文缩进/微调判据仅在原先随字高自动计算时联动更新，"
        "不写入页底Y或修改Profile的页眉/页尾模板。此按钮更新项目基准值；"
        "左侧自动复选项只允许逐页检测临时替换指定字段，不保存到下一页。"
        "横排固定页眉的实际正文起始Y仍由页眉比例决定。",
    )

    for title, name, auto_name in LAYOUT_ROWS:
        frame = row()
        if auto_name is None:
            # Noninteractive visual placeholder: these two parameters do not
            # have an automatic-detection policy in the backend.
            ttk.Checkbutton(
                frame, state="disabled",
                variable=tk.BooleanVar(value=False),
            ).pack(side="left", padx=0, pady=0)
        else:
            variable = app.quick_bool_vars.get(auto_name)
            if variable is None:
                variable = tk.BooleanVar(value=bool(getattr(app.settings, auto_name)))
                app.quick_bool_vars[auto_name] = variable
            checkbox = ttk.Checkbutton(
                frame, variable=variable,
                command=app._quick_parameter_changed,
            )
            checkbox.pack(side="left", padx=0, pady=0)
            auto_buttons.append(checkbox)

        # Reserve space for the scrollbar on small windows: label, percent,
        # pixels and unit suffixes still fit one line in a 280px palette.
        field_caption = caption(frame, title, 12)
        app._attach_tooltip(field_caption, COMPACT_FIELD_HELP[name])
        ttk.Entry(
            frame, textvariable=app.quick_vars[name],
            width=7 if name != "columns" else 5,
            justify="center",
        ).pack(side="left", padx=0, pady=0)
        if name != "columns":
            ttk.Label(frame, text="% ", width=2).pack(side="left", padx=0, pady=0)
            ttk.Entry(
                frame, textvariable=app.quick_pixel_vars[name],
                width=6, justify="center",
            ).pack(side="left", padx=0, pady=0)
            ttk.Label(frame, text="px", width=2).pack(side="left", padx=0, pady=0)

    _divider(ordinary_host)

    for title, name, labels in PROFILE_TEMPLATE_FIELDS:
        choice(name, title, tuple(labels))
        if name in {"profile_header_mode", "profile_footer_mode"}:
            percent_name = ("profile_header_percent" if name == "profile_header_mode"
                            else "profile_footer_percent")
            percent_row = row()
            percent_caption = caption(percent_row, "排除高度%", 15)
            app._attach_tooltip(percent_caption, COMPACT_FIELD_HELP[percent_name])
            percent_var = tk.StringVar()
            profile_vars[percent_name] = percent_var
            widget = ttk.Entry(percent_row, textvariable=percent_var, width=8)
            widget.pack(side="left", padx=0, pady=0)
            bind_event_aliases(widget, ("<Return>", "<FocusOut>"),
                               lambda _e, n=percent_name: save_field(n))
            profile_buttons[percent_name] = widget

    for title, name, _maxval in PROFILE_PERCENT_FIELDS[2:]:
        frame = row()
        side_caption = caption(frame, title, 15)
        app._attach_tooltip(side_caption, COMPACT_FIELD_HELP[name])
        variable = tk.StringVar()
        profile_vars[name] = variable
        widget = ttk.Entry(frame, textvariable=variable, width=8)
        widget.pack(side="left", padx=0, pady=0)
        bind_event_aliases(widget, ("<Return>", "<FocusOut>"),
                           lambda _e, n=name: save_field(n))
        profile_buttons[name] = widget
    choice("profile_first_page_variant", "A/B起始页", ("A", "B"))
    # The choice helper attaches the shared registry help to the always-enabled label.

    # Crop width is edited under 后期制作, not mixed with Profile geometry.

    _divider(ordinary_host)
    ordinary_visual_panel = build_ordinary_visual_evidence(app, ordinary_host)
    illustrated_panel = build_illustrated_profile_controls(app, illustrated_host)

    # Sync the compact menu after Project Profile edits or project changes.
    def refresh() -> None:
        nonlocal ui_syncing
        ui_syncing = True
        previous_quick_sync = bool(getattr(app, "_quick_syncing", False))
        app._quick_syncing = True
        try:
            for _title, name in PROFILE_TEXT_FIELDS:
                profile_vars[name].set(str(getattr(app.settings, name, "")))
            profile_vars["layout_reading_label"].set(
                READING_LABELS[reading_choice_from_settings(app.settings)]
            )
            profile_vars["profile_indent_label"].set(indent_type_label(app.settings))
            for _title, field, labels in PROFILE_TEMPLATE_FIELDS:
                current = str(getattr(app.settings, field))
                profile_vars[field].set(next(
                    (label for label, value in labels.items() if value == current),
                    next(iter(labels)),
                ))
            for _title, name, _bound in PROFILE_PERCENT_FIELDS:
                profile_vars[name].set(_profile_percent_text(getattr(app.settings, name)))
            profile_vars["profile_first_page_variant"].set(
                str(getattr(app.settings, "profile_first_page_variant", "A")),
            )
            for _title, _name, auto_name in LAYOUT_ROWS:
                if auto_name is not None:
                    app.quick_bool_vars[auto_name].set(bool(getattr(app.settings, auto_name)))
            master.set(bool(app.settings.ordinary_auto_layout))
            displayed_inputs.update({name: str(var.get()).strip()
                                     for name, var in profile_vars.items()})
        finally:
            app._quick_syncing = previous_quick_sync
            ui_syncing = False
        refresh_enabled()
        ordinary_visual_panel.refresh_from_settings()
        illustrated_panel.refresh_from_settings()
        kind_refresh()

    panel.refresh_from_settings = refresh  # type: ignore[attr-defined]
    refresh()
    return panel


__all__ = [
    "PROFILE_TEXT_FIELDS", "LAYOUT_ROWS", "PROFILE_TEMPLATE_FIELDS",
    "PROFILE_PERCENT_FIELDS", "build_layout_profile_menu",
]
