"""In-process Settings Center retry fence after an uncertain disk publication.

This does not lock files or recover a transaction. Only cooperating Settings
Center and wordslist writers honor this in-process fence.
Project identity, not equality, scopes the fence to the loaded project.
"""
from __future__ import annotations


def publication_warning(dialog):
    parent = dialog.parent
    # The dialog itself remains fenced even if a caller swaps its parent project.
    reason = getattr(dialog, "_settings_publication_warning", "")
    if reason:
        return reason
    return project_publication_warning(parent)


def project_publication_warning(parent):
    """Return the fence for the currently loaded project, if any."""
    project = getattr(parent, "project", None)
    if project is not None and getattr(parent, "_settings_uncertain_project", None) is project:
        return getattr(parent, "_settings_uncertain_message", "磁盘配置未确认；请核对并重新加载项目。")
    return ""


def mark_project_publication_uncertain(parent, project, reason):
    """Fence the loaded project without requiring an active Settings dialog."""
    if project is not None and getattr(parent, "project", None) is project:
        parent._settings_uncertain_project = project
        parent._settings_uncertain_message = reason


def mark_publication_uncertain(dialog, reason):
    """Keep the draft, but prohibit automatic or manual Settings Center retries."""
    parent = dialog.parent
    project = getattr(parent, "project", None)
    dialog._settings_publication_warning = reason
    mark_project_publication_uncertain(parent, project, reason)


def publish_project_settings(parent, project, proposed, target, *, label="项目参数"):
    """Publish a prepared settings value without overwriting a fenced project."""
    if project is None or getattr(parent, "project", None) is not project:
        raise RuntimeError("项目已变化；已取消参数保存。")
    if warning := project_publication_warning(parent):
        raise RuntimeError(warning)
    try:
        proposed.to_json(target)
    except Exception as exc:
        reason = f"{label}保存未确认：{exc}。请核对磁盘配置并重新加载项目。"
        mark_project_publication_uncertain(parent, project, reason)
        raise RuntimeError(reason) from exc


class PrepublicationValidationError(ValueError):
    """A validation rejection before entering any file publication."""
