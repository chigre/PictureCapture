"""Pre-commit guard for a prepared project switch."""
from __future__ import annotations

from tkinter import TclError


def prepare_project_switch(app, previous_project, *, save_previous, sources_current) -> bool:
    """Refuse before replacing the old session; do not mutate its ownership."""
    def refuse(message):
        app.status_var.set(message)
        return False

    if app.project is not previous_project:
        return refuse("原项目已变化，已取消本次打开项目；请重新选择。")
    if app._batch_active or app._ui_worker_key_active("profile-validation"):
        return refuse("后台任务尚未完成，已保留当前项目；请稍后重试。")
    review = getattr(app, "review_window", None)
    if review is not None:
        try:
            if review.winfo_exists():
                return refuse("请先关闭词条校对窗口并完成保存，再切换项目。")
        except (TclError, AttributeError):
            pass
    try:
        save_previous()
    except (OSError, RuntimeError, ValueError, TclError):
        return refuse("当前项目保存未确认，已取消切换项目；请检查后重试。")
    if not sources_current():
        return refuse("目标项目页面在后台加载期间变化或无法核验，已保留当前项目；请重新打开。")
    return True
