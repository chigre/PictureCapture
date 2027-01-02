"""Page-owned warnings for a confirmed review save; no persisted state."""
from __future__ import annotations

AUXILIARY_WARNING = "附属界面或状态未刷新。"
MAIN_EDITOR_PENDING_WARNING = "本次校对内容已保存；主界面有新输入或同步未确认，请核对后再保存。"
EVIDENCE_WARNING = "本地校对操作日志写入失败。"
SETTINGS_WARNING = "本次校对内容已保存；显示参数未确认保存，请核对磁盘配置。"
MANUAL_PENDING_WARNING = "原词和简体已保存，但人工选择记录未确认；请核对后重试，不要切页。"


class ReviewSaveSourceChanged(OSError):
    """The page files changed during a save, not a filesystem permission error."""


class ReviewEditorTextConflict(RuntimeError):
    """Two live editors have independently staged different headwords."""


def manual_selection_pending(app) -> bool:
    return any(app.__dict__.get(key) is not None for key in (
        "_pending_manual_override_path", "_pending_manual_override_payload",
        "_pending_manual_override_origin",
    ))


def _current_warnings(app) -> tuple[str, ...]:
    state = app.__dict__.get("_review_save_warning_state")
    if state is not None:
        project, page, warnings = state
        if project is app.__dict__.get("project") and page == app.__dict__.get("current_page"):
            return warnings
    return ()


def reset_review_save_warnings(app, *, auxiliary_failed: bool) -> None:
    app.__dict__.pop("_review_save_warning_state", None)
    if auxiliary_failed:
        add_review_save_warning(app, AUXILIARY_WARNING)


def add_review_save_warning(app, warning: str) -> None:
    warnings = _current_warnings(app)
    if warning not in warnings:
        app.__dict__["_review_save_warning_state"] = (
            app.__dict__.get("project"), app.__dict__.get("current_page"), (*warnings, warning),
        )


def clear_review_save_warning(app, warning: str) -> None:
    remaining = tuple(item for item in _current_warnings(app) if item != warning)
    if remaining:
        app.__dict__["_review_save_warning_state"] = (
            app.__dict__.get("project"), app.__dict__.get("current_page"), remaining,
        )
    elif _current_warnings(app):
        app.__dict__.pop("_review_save_warning_state", None)


def review_save_warning_suffix(app) -> str:
    return "".join(" " + warning for warning in _current_warnings(app))


def flush_optional_proofreading_evidence(app) -> bool:
    """Attempt both post-commit journals; return True if either failed."""
    failed = False
    for name in ("_flush_proofreading_candidate_evidence", "_flush_proofreading_add_evidence"):
        try:
            callback = getattr(app, name, None)
            if callable(callback) and callback() is False:
                failed = True
        except Exception:
            failed = True
    if failed:
        add_review_save_warning(app, EVIDENCE_WARNING)
    return failed


def refresh_saved_page_status(app, index: int, *, line_count: int | None = None) -> bool:
    """Keep optional display/cache failures separate from a confirmed page save."""
    failed = False
    if line_count is not None:
        try:
            app._refresh_word_fill_check_from_line_count(index, line_count, persist=True)
        except Exception:
            failed = True
    try:
        app._update_page_row(index)
    except Exception:
        failed = True
    if failed:
        add_review_save_warning(app, AUXILIARY_WARNING)
    return failed
