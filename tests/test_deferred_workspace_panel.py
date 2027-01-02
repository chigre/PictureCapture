"""Native deferred panel lifecycle and shared-wheel behavior."""
import tkinter as tk
from tkinter import ttk

import pytest

from picture_capture.ui.deferred_workspace_panel import (
    DeferredWorkspacePanel, tag_popup_wheel_subtree,
)


@pytest.fixture
def root():
    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("native Tk display unavailable")
    try:
        yield window
    finally:
        window.destroy()


def test_passive_refresh_is_inert_and_first_use_reads_current_state(root):
    state = {"value": "old"}
    calls = []
    def build(parent):
        calls.append("build")
        panel = ttk.Frame(parent)
        var = tk.StringVar(master=panel, value=state["value"])
        panel.entry = ttk.Entry(panel, textvariable=var)
        panel.entry.pack()
        panel.refresh_from_settings = lambda: var.set(state["value"])
        return panel
    host = DeferredWorkspacePanel(root, build=build, prepare=lambda p: calls.append("prepare"))
    host.refresh_from_settings()
    root.update_idletasks()
    assert calls == [] and not host.winfo_children()
    state["value"] = "啁𠯩"
    panel = host.ensure_ready()
    host.pack()
    root.update()
    assert panel.entry.get() == "啁𠯩"
    assert host.ensure_ready() is panel and calls == ["build", "prepare"]
    state["value"] = "changed project"
    host.refresh_from_settings()
    assert panel.entry.get() == state["value"]
    host.pack_forget()
    host.pack()
    assert host.ensure_ready() is panel
    assert len(host.winfo_children()) == 1


def test_failed_first_use_destroys_partial_tree_and_can_retry(root):
    calls = []
    def build(parent):
        panel = ttk.Frame(parent)
        ttk.Entry(panel).pack()
        calls.append(panel)
        if len(calls) == 1:
            raise ValueError("injected build failure")
        return panel
    host = DeferredWorkspacePanel(root, build=build, prepare=lambda p: None)
    with pytest.raises(ValueError, match="injected"):
        host.ensure_ready()
    assert not calls[0].winfo_exists() and not host.winfo_children()
    host.refresh_from_settings()
    assert host.ensure_ready() is calls[1]
    assert host.ensure_ready() is calls[1]


def test_failed_prepare_does_not_publish_panel(root):
    def prepare(panel):
        raise RuntimeError("appearance failed")
    host = DeferredWorkspacePanel(root, build=ttk.Frame, prepare=prepare)
    with pytest.raises(RuntimeError, match="appearance"):
        host.ensure_ready()
    assert not host.winfo_children()
    host.refresh_from_settings()


def test_late_children_share_existing_wheel_scripts_and_instance_priority(root):
    popup = ttk.Frame(root)
    popup.pack()
    calls = []
    tag = "PCDeferredWheelTest"
    root.bind_class(tag, "<MouseWheel>", lambda event: calls.append("shared") or "break")
    def build(parent):
        panel = ttk.Frame(parent)
        panel.target = ttk.Combobox(panel, values=("a", "b"))
        panel.target.pack()
        panel.target.bind("<MouseWheel>", lambda event: calls.append("instance"))
        return panel
    host = DeferredWorkspacePanel(popup, build=build,
                                  prepare=lambda p: tag_popup_wheel_subtree(p, tag))
    tag_popup_wheel_subtree(popup, tag)
    panel = host.ensure_ready()
    host.pack()
    root.update()
    assert panel.target.bindtags()[1] == tag
    before = panel.target.bindtags()
    tag_popup_wheel_subtree(panel, tag)
    assert panel.target.bindtags() == before
    panel.target.event_generate("<MouseWheel>", delta=120)
    assert calls == ["instance", "shared"]
    panel.target.bind("<MouseWheel>", lambda event: "break")
    calls.clear()
    panel.target.event_generate("<MouseWheel>", delta=120)
    assert not calls
