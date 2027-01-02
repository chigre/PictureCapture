"""First-use construction for self-contained, noncritical workspace panels."""
from __future__ import annotations

from tkinter import ttk


def tag_popup_wheel_subtree(widget, tag):
    """Attach the existing shared bindtag after each instance's own tag."""
    stack = [widget]
    while stack:
        child = stack.pop()
        tags = tuple(child.bindtags())
        own = str(child)
        if tag not in tags and own in tags:
            position = tags.index(own) + 1
            child.bindtags(tags[:position] + (tag,) + tags[position:])
        stack.extend(child.winfo_children())


class DeferredWorkspacePanel(ttk.Frame):
    """A stable frame whose private widget tree is built only on selection.

    The builder must own presentation only: no required startup state, shared
    traces, persistence, or globally referenced controls. Passive refreshes
    never materialize the panel. Construction stays on the native Tk thread.
    """

    def __init__(self, parent, *, build, prepare):
        super().__init__(parent)
        self._build_panel = build
        self._prepare_panel = prepare
        self._panel = None
        self._building = False

    def ensure_ready(self):
        if self._panel is not None:
            return self._panel
        if self._building:
            raise RuntimeError("recursive workspace panel construction")
        self._building = True
        try:
            panel = self._build_panel(self)
            if panel.master is not self:
                raise ValueError("workspace panel must belong to its deferred host")
            self._prepare_panel(panel)
            panel.pack(fill="both", expand=True)
            self._panel = panel
            return panel
        except BaseException:
            # No partial controls or published panel on a failed first use.
            # Builders here own only the children of this private frame.
            for child in self.winfo_children():
                child.destroy()
            raise
        finally:
            self._building = False

    def refresh_from_settings(self):
        panel = self._panel
        if panel is not None:
            refresh = getattr(panel, "refresh_from_settings", None)
            if callable(refresh):
                refresh()
