"""UI refresh after Settings Center persistence has completed.

A failed presentation callback must not turn a confirmed write into a failed
save, restore old model values or cause the same draft to be published again.
"""
from __future__ import annotations

import logging

_LOG = logging.getLogger(__name__)


def finish_saved_settings(dialog, *, reload_wordslist=None, close=False,
                          show_errors=False, messagebox=None):
    """Attempt independent UI effects; persistence is already confirmed."""
    errors = []

    def attempt(label, callback):
        try:
            callback()
        except Exception as exc:
            errors.append(f"{label}：{exc}")
            _LOG.exception("Settings saved; %s failed", label)
            return False
        return True

    if reload_wordslist is not None:
        dialog._settings_wordslist_refresh_pending = not attempt(
            "参考词表刷新", reload_wordslist,
        )
    attempt("快捷参数同步", lambda: dialog.parent.sync_quick_settings())
    attempt("主界面刷新", lambda: dialog.parent.redraw())

    def report():
        warning = "参数已保存；界面刷新未完成：" + "；".join(errors) if errors else ""
        dialog._settings_refresh_warning = warning
        if warning:
            status = getattr(dialog.parent, "status_var", None)
            if status is not None:
                try:
                    status.set(warning)
                except Exception:
                    _LOG.exception("Could not display settings refresh warning")
        return warning

    warning = report()
    if warning and (show_errors or close) and messagebox is not None:
        try:
            messagebox.showwarning("参数已保存", warning, parent=dialog)
        except Exception:
            _LOG.exception("Could not show settings refresh warning")
    if close and not attempt("关闭设置窗口", lambda: dialog.destroy()):
        report()
    # True is the save outcome, not a claim that all presentation effects
    # succeeded. A subsequent clean save can retry the refresh without I/O.
    return True
