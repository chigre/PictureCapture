"""Pre-commit guard for a prepared project switch."""
from __future__ import annotations

from tkinter import TclError


def parameter_editor_blocker(app):
    """Modeless editors own project-specific drafts and delayed callbacks."""
    for attribute, label in (("_settings_dialog", "设置中心"),
                             ("_project_profile_wizard", "项目 Profile")):
        window = getattr(app, attribute, None)
        if window is None:
            continue
        try:
            if window.winfo_exists():
                return f"请先保存并关闭{label}，再切换项目。"
        except (TclError, AttributeError, RuntimeError):
            return f"{label}窗口状态暂不可确认；已保留当前项目。"
    return None


def prepare_project_switch(app, previous_project, *, save_previous, sources_current) -> bool:
    """Refuse before replacing the old session; do not mutate its ownership."""
    def refuse(message):
        app.status_var.set(message)
        return False

    def blocked():
        if app.project is not previous_project:
            return "原项目已变化，已取消本次打开项目；请重新选择。"
        if app._batch_active or app._ui_worker_key_active("profile-validation"):
            return "后台任务尚未完成，已保留当前项目；请稍后重试。"
        editor_reason = parameter_editor_blocker(app)
        if editor_reason:
            return editor_reason
        review = getattr(app, "review_window", None)
        if review is not None:
            try:
                if review.winfo_exists():
                    return "请先关闭词条校对窗口并完成保存，再切换项目。"
            except (TclError, AttributeError, RuntimeError):
                return "校对窗口状态暂不可确认；已保留当前项目，请核对后重试。"
        return None

    reason = blocked()
    if reason:
        return refuse(reason)
    try:
        saved = save_previous()
    except (OSError, RuntimeError, ValueError, TclError):
        saved = False
    if saved is False:
        return refuse("当前项目保存未确认，已取消切换项目；请检查后重试。")
    reason = blocked()
    if reason:
        return refuse(reason)
    try:
        current = sources_current()
    except (OSError, RuntimeError, ValueError, TclError):
        current = False
    if not current:
        return refuse("目标项目页面在后台加载期间变化或无法核验，已保留当前项目；请重新打开。")
    reason = blocked()
    if reason:
        return refuse(reason)
    return True


def verify_project_page_ready(*, expected, observe_sources, marker_present, recover_pending) -> bool:
    """Never commit a snapshot decoded before an interrupted transaction was recovered."""
    if marker_present():
        # Recovery may update a manual-selection sidecar not covered by the
        # ordinary page stamp. Always require a fresh decode after recovery.
        recover_pending()
        return False
    if expected is None or expected != observe_sources():
        return False
    return not marker_present()
