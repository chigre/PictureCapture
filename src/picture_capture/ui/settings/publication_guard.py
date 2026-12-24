"""In-process Settings Center retry fence after an uncertain disk publication.

This does not lock files, recover a transaction or guard other writers.
Project identity, not equality, scopes the fence to the loaded project.
"""
from __future__ import annotations


def publication_warning(dialog):
    parent = dialog.parent
    project = getattr(parent, "project", None)
    # The dialog itself remains fenced even if a caller swaps its parent project.
    reason = getattr(dialog, "_settings_publication_warning", "")
    if reason:
        return reason
    if project is not None and getattr(parent, "_settings_uncertain_project", None) is project:
        return getattr(parent, "_settings_uncertain_message", "磁盘配置未确认；请核对并重新加载项目。")
    return ""


def mark_publication_uncertain(dialog, reason):
    """Keep the draft, but prohibit automatic or manual Settings Center retries."""
    parent = dialog.parent
    project = getattr(parent, "project", None)
    dialog._settings_publication_warning = reason
    if project is not None:
        parent._settings_uncertain_project = project
        parent._settings_uncertain_message = reason


class PrepublicationValidationError(ValueError):
    """A validation rejection before entering any file publication."""
