"""In-process Settings Center retry fence after an uncertain disk publication.

This does not lock files or recover a transaction. Only cooperating GUI
writers honor this in-process fence.
Project identity, not equality, scopes the fence to the loaded project.
"""
from __future__ import annotations
from copy import copy


def publication_warning(dialog):
    parent = dialog.parent
    # The dialog itself remains fenced even if a caller swaps its parent project.
    reason = vars(dialog).get("_settings_publication_warning", "")
    if reason:
        return reason
    return project_publication_warning(parent)


def project_publication_warning(parent):
    """Return the fence for the currently loaded project, if any."""
    # These are instance-owned GUI fields, never Tk interpreter attributes.
    # Tk.__getattr__ recurses on a compatibility shell created with __new__.
    state = vars(parent)
    project = state.get("project")
    if project is not None and state.get("_settings_uncertain_project") is project:
        return state.get("_settings_uncertain_message", "磁盘配置未确认；请核对并重新加载项目。")
    return ""


def mark_project_publication_uncertain(parent, project, reason):
    """Fence the loaded project without requiring an active Settings dialog."""
    if project is not None and vars(parent).get("project") is project:
        parent._settings_uncertain_project = project
        parent._settings_uncertain_message = reason


def mark_publication_uncertain(dialog, reason):
    """Keep the draft, but prohibit automatic or manual Settings Center retries."""
    parent = dialog.parent
    project = vars(parent).get("project")
    dialog._settings_publication_warning = reason
    mark_project_publication_uncertain(parent, project, reason)


def publish_project_settings(parent, project, proposed, target, *, label="项目参数"):
    """Publish a prepared settings value without overwriting a fenced project."""
    if project is None or vars(parent).get("project") is not project:
        raise RuntimeError("项目已变化；已取消参数保存。")
    if warning := project_publication_warning(parent):
        raise RuntimeError(warning)
    try:
        proposed.to_json(target)
    except Exception as exc:
        reason = f"{label}保存未确认：{exc}。请核对磁盘配置并重新加载项目。"
        mark_project_publication_uncertain(parent, project, reason)
        raise RuntimeError(reason) from exc


def publish_page_bookmarks(parent, project, bookmarks, target):
    """Keep both live bookmark lists untouched until disk confirms the edit."""
    proposed = copy(parent.settings)
    proposed.page_bookmarks = list(bookmarks)
    publish_project_settings(parent, project, proposed, target, label="页面书签")
    parent.settings.page_bookmarks = list(proposed.page_bookmarks)
    project.settings.page_bookmarks = list(proposed.page_bookmarks)


class PrepublicationValidationError(ValueError):
    """A validation rejection before entering any file publication."""
