"""Read-only drawing shortcut using the live replay and editor geometry."""
from __future__ import annotations

from typing import Any

from .overlay_layout_helpers import canonical_headword_marker_span, effective_overlay_column_width


def marker_segments(entries, geometry, settings) -> list[tuple[int, int, int, int]]:
    """Copy only final source-space endpoints, including rotated/RTL pages."""
    from ..processing import column_index

    segments = []
    for item in entries:
        _, v = geometry.source_to_canonical(item.x, item.y)
        column = column_index(item.x, geometry, item.y)
        width = effective_overlay_column_width(geometry, column, settings.column_width)
        left, right = canonical_headword_marker_span(
            geometry.x_at(column, v), width, settings.right_ratio,
        )
        start, end = geometry.transform.canonical_marker_to_source(
            (left, v), (right, v), geometry.source_size,
        )
        segments.append((*start, *end))
    return segments


def preview_current_page(app: Any) -> None:
    """Use the shared window even when a replay is already in flight."""
    from .layout_visualization_ui_v3 import toggle_layout_step_replay

    if getattr(app, "image", None) is None:
        app.status_var.set("请先打开要试画的词典页。")
        return
    app._layout_step_replay_var.set(True)
    toggle_layout_step_replay(app)
    window = app._layout_step_replay_window
    window.preview_final = True
    window.before.set(False)
    window.refresh()
    if window._trace is not None:
        window.step(len(window._trace.stages))
