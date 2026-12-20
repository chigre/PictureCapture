"""Native sidebar regression: check settled geometry and exact grid restoration.

Window-manager Configure/Map delivery is not synchronized by update_idletasks
on every Tk platform. Drive the native event loop to an explicit bounded
geometry condition; do not compare transient 1-pixel snapshots from two trees.
"""
from types import SimpleNamespace
from time import monotonic, sleep
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.app import PictureCaptureApp


def _make_sidebar(root, states):
    sidebar = ttk.Frame(root)
    sidebar.pack(fill="both", expand=True)
    content = ttk.Frame(sidebar)
    content.pack(fill="x")
    content.columnconfigure(0, weight=1)
    owner = SimpleNamespace(
        sidebar=sidebar, section_expanded=dict(states), _collapsible_sections={},
        update_idletasks=root.update_idletasks,
    )
    owner._set_section_expanded = lambda section, expanded, **kw: (
        PictureCaptureApp._set_section_expanded(owner, section, expanded, **kw)
    )
    for index, key in enumerate(states):
        variable = tk.StringVar(master=root, value="▾ " + key)
        label = ttk.Label(content, textvariable=variable)
        section = ttk.LabelFrame(content, labelwidget=label, padding=5)
        section._collapse_key = section._collapse_title = key
        section._collapse_label = label
        section._collapse_title_var = variable
        section.grid(row=index, column=0, sticky="ew")
        section.columnconfigure(1, weight=1)
        # Keep all tested states within the available native viewport.
        for i in range(4):
            ttk.Label(section, text=f"field {i}").grid(row=i, column=0)
            ttk.Entry(section).grid(row=i, column=1, sticky="ew")
        owner._collapsible_sections[key] = section
    return owner


def _settle(root, predicate, description):
    deadline = monotonic() + 3.0
    while True:
        root.update()
        if predicate():
            return
        if monotonic() >= deadline:
            pytest.fail(f"native sidebar geometry did not settle: {description}")
        sleep(.01)


def _children(section):
    return [w for w in section.winfo_children() if w is not section._collapse_label]


def _grid_options(section):
    return tuple(dict(w.grid_info()) for w in _children(section))


def _visible_geometry(owner):
    return all(
        section.winfo_ismapped() and section._collapse_label.winfo_ismapped()
        and section.winfo_width() > 1
        and section.winfo_height() == section.winfo_reqheight()
        and section.winfo_height() >= section._collapse_label.winfo_reqheight()
        for section in owner._collapsible_sections.values()
    )


def _assert_state(root, owner, states, initial_grid):
    _settle(root, lambda: _visible_geometry(owner), repr(states))
    assert owner.section_expanded == states
    for key, section in owner._collapsible_sections.items():
        expanded = states[key]
        assert bool(section.grid_propagate()) == expanded
        assert section._collapse_title_var.get() == ("▾ " if expanded else "▸ ") + key
        if expanded:
            assert _grid_options(section) == initial_grid[key]
            assert all(w.winfo_manager() == "grid" and w.winfo_ismapped()
                       for w in _children(section))
        else:
            height = max(26, section._collapse_label.winfo_reqheight() + 8)
            assert int(section.cget("height")) == height
            assert section.winfo_reqheight() == height
            assert all(not w.winfo_manager() and not w.winfo_ismapped()
                       for w in _children(section))


@pytest.mark.parametrize("states", [
    {"preprocess": False, "normal": True, "aux": False, "ocr": False,
     "actions": False, "postproduction": False, "pages": True},
    {"normal": True, "pages": True},
    {"normal": False, "pages": False},
])
def test_initial_sidebar_preserves_native_geometry_and_reexpand(states):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    try:
        root.geometry("450x700+0+0")
        _settle(root, lambda: root.winfo_ismapped() and root.winfo_width() > 1,
                "root mapping")
        owner = _make_sidebar(root, states)
        initial_grid = {key: _grid_options(section)
                        for key, section in owner._collapsible_sections.items()}

        # Use the real app facade, including its dependency injection.
        PictureCaptureApp._apply_initial_section_states(owner)
        _assert_state(root, owner, states, initial_grid)

        # Each section must round-trip without losing its original grid
        # placement, content visibility or native title size.
        for key, section in owner._collapsible_sections.items():
            toggled = dict(states)
            toggled[key] = not states[key]
            owner._set_section_expanded(section, toggled[key], persist=False)
            _assert_state(root, owner, toggled, initial_grid)
            owner._set_section_expanded(section, states[key], persist=False)
            _assert_state(root, owner, states, initial_grid)
    finally:
        root.destroy()
