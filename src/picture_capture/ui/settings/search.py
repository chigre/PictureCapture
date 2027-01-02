"""Search existing Settings Center controls without creating a second editor."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from .help_catalog import SETTING_LABELS, SETTING_HELP, CHECK_HELP
from .crop import CROP_CONTROL_HELP
from ...crop.settings import (
    SINGLE_LINE_MERGE_KEY, UNLINED_FILTER_ENABLED_KEY,
    UNLINED_FILTER_BLANK_KEY, UNLINED_LEFT_WHITE_PERCENT_KEY,
)
from ...crop.single_line_merge_settings import MERGE_HELP, MERGE_LABEL
from ...crop.unlined_export_filter_settings import FILTER_HELP, FILTER_LABEL, BLANK_HELP, BLANK_LABEL, THRESHOLD_HELP


def match_parameters(query, entries):
    """Rank title/key matches ahead of help-only matches; preserve UI order."""
    terms = query.casefold().split()
    if not terms:
        return []
    ranked = []
    for index, entry in enumerate(entries):
        key, title, body, *_ = entry
        primary = f"{title} {key}".casefold()
        full = f"{primary} {body}".casefold()
        if all(term in full for term in terms):
            score = 0 if all(term in primary for term in terms) else 1
            ranked.append((score, index, entry))
    return [entry for _, _, entry in sorted(ranked)]


def collect_parameters(dialog):
    """Inspect only existing variable-backed controls, including hidden groups."""
    ordinary = {str(var): name for name, var in dialog.vars.items()}
    crop = {str(var): name for name, var in dialog.crop_vars.items()}
    crop_help = {
        **CROP_CONTROL_HELP,
        SINGLE_LINE_MERGE_KEY: (MERGE_LABEL, MERGE_HELP),
        UNLINED_FILTER_ENABLED_KEY: (FILTER_LABEL, FILTER_HELP),
        UNLINED_FILTER_BLANK_KEY: (BLANK_LABEL, BLANK_HELP),
        UNLINED_LEFT_WHITE_PERCENT_KEY: ("左侧连续白宽占比阈值", THRESHOLD_HELP),
    }
    entries = []
    seen = set()

    def visit(widget, page):
        for option in ("textvariable", "variable"):
            try:
                variable = str(widget.cget(option))
            except (tk.TclError, KeyError):
                continue
            name = ordinary.get(variable) or crop.get(variable)
            if name is None:
                continue
            identity = (page, name)
            if identity not in seen:
                seen.add(identity)
                if variable in crop:
                    title, body = crop_help.get(name, (name, ""))
                else:
                    try:
                        label = str(widget.cget("text"))
                    except (tk.TclError, KeyError):
                        label = ""
                    title = SETTING_LABELS.get(name) or label or dialog._field_meta.get(name, (name, str))[0]
                    body = SETTING_HELP.get(name, CHECK_HELP.get(name, ""))
                entries.append((name, title, body, page, widget))
            break
        for child in widget.winfo_children():
            visit(child, page)

    for page in dialog.notebook.tabs():
        visit(dialog.nametowidget(page), page)
    # Non-StringVar editors are registered by their actual physical owner.
    # Do not duplicate them or treat action buttons as stored parameters.
    for name, title, body, page, widget in getattr(dialog, "_settings_search_extra", ()):
        page = str(page)
        if (page, name) not in seen:
            entries.append((name, title, body, page, widget))
            seen.add((page, name))
    return entries


def reveal_parameter(dialog, entry):
    name, title, body, page, widget = entry
    dialog.notebook.select(page)
    ancestor = widget
    while ancestor is not None:
        reveal = dialog._settings_search_expanders.get(str(ancestor))
        if reveal is not None:
            reveal()
        ancestor = getattr(ancestor, "master", None)

    def locate():
        try:
            canvas = dialog._settings_canvases.get(str(page))
            if canvas is not None:
                bbox = canvas.bbox("all")
                if bbox and bbox[3] > bbox[1]:
                    top = canvas.canvasy(0) + widget.winfo_rooty() - canvas.winfo_rooty()
                    canvas.yview_moveto(max(0.0, (top - bbox[1] - 16) / (bbox[3] - bbox[1])))
            widget.focus_set()
            dialog._show_settings_help(title, body)
        except tk.TclError:
            pass
    dialog.after_idle(locate)


def build_parameter_search(dialog, parent):
    query = tk.StringVar()
    entry = ttk.Entry(parent, textvariable=query, width=18)
    menu = tk.Menu(parent, tearoff=False)

    def search(_event=None):
        menu.delete(0, "end")
        matches = match_parameters(query.get(), collect_parameters(dialog))
        for result in matches[:35]:
            _, title, _, page, _ = result
            label = dialog.notebook.tab(page, "text")
            menu.add_command(label=f"{label} · {title}",
                             command=lambda target=result: reveal_parameter(dialog, target))
        if not matches:
            menu.add_command(label="请输入名称或关键词" if not query.get().strip() else "未找到匹配参数", state="disabled")
        elif len(matches) > 35:
            menu.add_command(label=f"另有 {len(matches)-35} 项，请缩小关键词范围", state="disabled")
        try:
            menu.tk_popup(entry.winfo_rootx(), entry.winfo_rooty() + entry.winfo_height())
        finally:
            menu.grab_release()
        return "break"

    button = ttk.Button(parent, text="查找参数", command=search)
    button.pack(side="right")
    entry.pack(side="right", padx=(4, 6), fill="x", expand=True)
    entry.bind("<Return>", search)
    dialog.bind("<Control-f>", lambda _e: (entry.focus_set(), "break")[-1], add="+")
