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
