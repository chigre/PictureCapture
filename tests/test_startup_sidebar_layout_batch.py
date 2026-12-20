"""Real Tk geometry parity for startup's batched collapsed section settling."""
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.app import PictureCaptureApp
from picture_capture.ui.main_sidebar_sections import _set_section_expanded

DEPS = {"tk": tk, "ttk": ttk}


def _make_sidebar(root, states):
    sidebar = ttk.Frame(root)
    sidebar.pack(fill="both", expand=True)
    sidebar.columnconfigure(0, weight=1)
    owner = SimpleNamespace(
        sidebar=sidebar, section_expanded=dict(states), _collapsible_sections={},
        update_idletasks=root.update_idletasks,
    )
    for index, key in enumerate(states):
        variable = tk.StringVar(master=root, value="▾ " + key)
        label = ttk.Label(sidebar, textvariable=variable)
        section = ttk.LabelFrame(sidebar, labelwidget=label, padding=5)
        section._collapse_key = section._collapse_title = key
        section._collapse_label = label
        section._collapse_title_var = variable
        section.grid(row=index, column=0, sticky="ew")
        section.columnconfigure(1, weight=1)
        for i in range(8):
            ttk.Label(section, text=f"field {i}").grid(row=i, column=0)
            ttk.Entry(section).grid(row=i, column=1, sticky="ew")
        owner._collapsible_sections[key] = section
    return owner


def _snapshot(owner):
    return [
        (key, section.winfo_width(), section.winfo_height(),
         section.winfo_reqheight(), bool(section.grid_propagate()),
         section._collapse_title_var.get(),
         tuple((w.winfo_manager(), dict(w.grid_info())) for w in section.winfo_children()
               if w is not section._collapse_label))
        for key, section in owner._collapsible_sections.items()
    ]


@pytest.mark.parametrize("states", [
    {"preprocess": False, "normal": True, "aux": False, "ocr": False,
     "actions": False, "postproduction": False, "pages": True},
    {"normal": True, "pages": True},
    {"normal": False, "pages": False},
])
def test_initial_sidebar_batch_preserves_native_geometry_and_reexpand(states):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    try:
        root.geometry("450x700+0+0")
        baseline = _make_sidebar(root, states)
        for key, section in baseline._collapsible_sections.items():
            _set_section_expanded(baseline, section, states[key], persist=False, deps=DEPS)
        root.update_idletasks()
        expected = _snapshot(baseline)
        for key, section in baseline._collapsible_sections.items():
            _set_section_expanded(baseline, section, True, persist=False, deps=DEPS)
        root.update_idletasks()
        expected_expanded = _snapshot(baseline)
        baseline.sidebar.destroy()

        candidate = _make_sidebar(root, states)
        calls = []
        def settle():
            calls.append(1)
            root.update_idletasks()
        candidate.update_idletasks = settle
        # Exercise the real facade and its dependency injection, not just
        # the domain helper in isolation.
        PictureCaptureApp._apply_initial_section_states(candidate)
        assert len(calls) == int(not all(states.values()))
        root.update_idletasks()
        # Tk names differ between independently built widget trees. Compare
        # grid placement/options without the parent widget identity.
        def canonical(rows):
            return [(*row[:-1], tuple((manager, {k: v for k, v in info.items() if k != "in"})
                                     for manager, info in row[-1])) for row in rows]
        assert canonical(_snapshot(candidate)) == canonical(expected)
        assert candidate.section_expanded == states
        for key, section in candidate._collapsible_sections.items():
            _set_section_expanded(candidate, section, True, persist=False, deps=DEPS)
        root.update_idletasks()
        assert canonical(_snapshot(candidate)) == canonical(expected_expanded)
    finally:
        root.destroy()
