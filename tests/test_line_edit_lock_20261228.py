from types import SimpleNamespace

from picture_capture.ui.line_edit_lock import block_line_edit_if_locked, is_line_edit_locked


class Status:
    def __init__(self):
        self.value = ""
    def set(self, value):
        self.value = value


def test_line_edit_lock_is_off_by_default_and_does_not_block():
    app = SimpleNamespace(status_var=Status())
    assert not is_line_edit_locked(app)
    assert block_line_edit_if_locked(app, "新增词条画线") is False
    assert app.status_var.value == ""


def test_line_edit_lock_blocks_geometry_edits_but_explains_text_is_available():
    app = SimpleNamespace(_line_edit_locked=True, status_var=Status())
    assert is_line_edit_locked(app)
    assert block_line_edit_if_locked(app, "删除词条画线") is True
    assert "删除词条画线" in app.status_var.value
    assert "文字仍可编辑" in app.status_var.value
    assert "【禁】" in app.status_var.value



def test_line_lock_cannot_be_enabled_inside_an_active_line_editor():
    from picture_capture.ui.line_edit_lock import toggle_line_edit_lock

    class Mode:
        def get(self):
            return True

    app = SimpleNamespace(
        _line_edit_locked=False,
        auxiliary_mode_var=Mode(),
        _section_editing=False,
        status_var=Status(),
    )
    toggle_line_edit_lock(app)
    assert app._line_edit_locked is False
    assert "先退出" in app.status_var.value


def test_line_lock_cannot_be_enabled_while_batch_is_running():
    from picture_capture.ui.line_edit_lock import toggle_line_edit_lock

    app = SimpleNamespace(
        _line_edit_locked=False,
        auxiliary_mode_var=SimpleNamespace(get=lambda: False),
        _section_editing=False,
        _batch_active=True,
        status_var=Status(),
    )
    toggle_line_edit_lock(app)
    assert app._line_edit_locked is False
    assert "批处理结束" in app.status_var.value


def test_line_lock_cannot_be_enabled_during_batch_completion():
    from picture_capture.ui.line_edit_lock import toggle_line_edit_lock

    app = SimpleNamespace(
        _line_edit_locked=False, _batch_active=False, _batch_finishing=True,
        status_var=Status(),
    )
    toggle_line_edit_lock(app)
    assert app._line_edit_locked is False
    assert "批处理结束" in app.status_var.value
