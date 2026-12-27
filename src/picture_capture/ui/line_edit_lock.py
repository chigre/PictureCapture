"""Persistent lock for PDIC separator-line geometry.

Text editors and text-only proofreading remain available while locked.
Auxiliary/SECTION guides and PPP geometry have their own editing modes.
"""
from __future__ import annotations


def is_line_edit_locked(app) -> bool:
    return bool(getattr(app, "_line_edit_locked", False))


def block_line_edit_if_locked(app, action: str = "修改词条画线") -> bool:
    if not is_line_edit_locked(app):
        return False
    status = getattr(app, "status_var", None)
    if status is not None:
        status.set(f"词条画线已锁定，不能{action}；文字仍可编辑。点击主界面【禁】解除锁定。")
    return True


def toggle_line_edit_lock(app) -> None:
    app._line_edit_locked = not is_line_edit_locked(app)
    from .workspace_tools import refresh_macaron_action_buttons
    refresh_macaron_action_buttons(app)
    try:
        controller = getattr(app, "session_controller", None)
        if controller is not None:
            controller.save_state()
    except (OSError, AttributeError, RuntimeError):
        pass
    if getattr(app, "image", None) is not None:
        try:
            app.redraw()
        except (AttributeError, RuntimeError):
            pass
    status = getattr(app, "status_var", None)
    if status is not None:
        if app._line_edit_locked:
            status.set("已锁定词条画线：禁止新增、删除和移动；文字仍可编辑。锁定状态跨页面并在重启后保留。点击【禁】解除。")
        else:
            status.set("词条画线锁定已解除：现在可以新增、删除和移动词条画线。")
