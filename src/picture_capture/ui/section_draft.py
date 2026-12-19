"""Keep failed SECTION edits owned by their page until persistence returns."""

from ..persistence.page_sections import SectionPublishConflict, SectionPublishRetry


def persist_sections(app):
    owner = vars(app).get("_pending_section_page")
    if owner is not None and (owner != app.current_page or app.image is None):
        raise RuntimeError("SECTION 草稿与当前页面不一致，已保留草稿。")
    if vars(app).get("_section_publish_retry") is None:
        app._section_publish_retry = SectionPublishRetry()
    app._pending_section_page = app.current_page
    app._persist_current_page_sections()
    app._pending_section_page = None
    vars(app).pop("_section_publish_retry", None)


def retry_sections(app):
    if vars(app).get("_pending_section_page") is None:
        return
    if getattr(app, "_batch_active", False):
        raise RuntimeError("SECTION 尚未保存，请在批量任务完成后重试。")
    persist_sections(app)
    app._sort_entries_reading_order()


def ready_for_transition(app):
    try:
        retry_sections(app)
    except SectionPublishConflict as exc:
        app.status_var.set(str(exc))
        return False
    except (OSError, RuntimeError, ValueError):
        app.status_var.set("SECTION 尚未保存，已保留当前页；请检查磁盘后重新保存。")
        return False
    return True
