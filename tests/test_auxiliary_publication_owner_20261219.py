"""Verify auxiliary publication after replace and preserve the live edit owner."""
from types import SimpleNamespace as NS

import pytest

from picture_capture.crop import auxiliary_lines as store
from picture_capture.ui import auxiliary_line_controller as ui


@pytest.mark.parametrize("scenario", ["normal", "noop", "foreign", "unreadable", "missing", "conflict", "replace_error"])
def test_auxiliary_publication_requires_exact_readback(tmp_path, monkeypatch, scenario):
    path = tmp_path / "page.json"
    path.write_bytes(b"old")
    native_replace = store.os.replace
    native_read = store._auxiliary_source
    reads = []

    def replace(src, dst):
        if scenario == "noop":
            return
        if scenario == "replace_error":
            raise OSError("injected replace error")
        native_replace(src, dst)
        if scenario == "foreign":
            dst.write_bytes(b"foreign")
        elif scenario == "missing":
            dst.unlink()

    def read(target):
        reads.append(target)
        if scenario == "unreadable" and len(reads) == 2:
            raise OSError("injected readback error")
        return native_read(target)

    monkeypatch.setattr(store.os, "replace", replace)
    monkeypatch.setattr(store, "_auxiliary_source", read)
    expected = b"other" if scenario == "conflict" else b"old"
    if scenario == "normal":
        published = store._publish_auxiliary_lines(path, [store.AuxiliaryLine(10, 20)], expected=expected)
        assert path.read_bytes() == published
    else:
        error = (store.AuxiliaryLineConflict if scenario == "conflict" else
                 OSError if scenario == "replace_error" else store.AuxiliaryPublicationUnconfirmed)
        with pytest.raises(error):
            store._publish_auxiliary_lines(path, [store.AuxiliaryLine(10, 20)], expected=expected)
    if scenario in ("noop", "conflict", "replace_error"):
        assert path.read_bytes() == b"old"
    elif scenario == "foreign":
        assert path.read_bytes() == b"foreign"
    assert not list(tmp_path.glob("*.tmp"))


def editor():
    row = store.AuxiliaryLine(10, 20)
    notices, redraws = [], []
    app = NS(project=object(), current_page="old.png", image=object(),
             _auxiliary_edits=store.AuxiliaryLineEdits([row]), _auxiliary_drag=None,
             status_var=NS(set=notices.append), redraw=lambda: redraws.append(True))
    controller = ui.AuxiliaryLineController(app)
    controller._saved_bytes = b"old"
    return app, controller, row, notices, redraws


@pytest.mark.parametrize("change", ["page", "project", "image", "list", "row", "source"])
def test_stage_boundary_rejects_replaced_owner(monkeypatch, change):
    app, controller, row, notices, redraws = editor()
    def stage(_):
        if change == "page":
            app.current_page = "new.png"
        elif change == "project":
            app.project = object()
        elif change == "image":
            app.image = object()
        elif change == "list":
            app._auxiliary_edits.lines = list(app._auxiliary_edits.lines)
        elif change == "row":
            app._auxiliary_edits.lines[0] = store.AuxiliaryLine(10, 20)
        else:
            controller._saved_bytes = b"new"
        return True
    monkeypatch.setattr(ui, "stage_main_only_editor_draft_for_view", stage)
    monkeypatch.setattr(ui, "publish_auxiliary_edit", lambda *_: pytest.fail("stale publication"))
    controller.delete_index(0)
    assert len(app._auxiliary_edits.lines) == 1 and not redraws
    assert "未保存" in notices[-1]


@pytest.mark.parametrize("switch", [False, True])
def test_post_publication_does_not_adopt_into_changed_editor(monkeypatch, switch):
    app, controller, row, notices, redraws = editor()
    original = app._auxiliary_edits
    newer = store.AuxiliaryLine(30, 40)
    def publish(page, rows, expected):
        assert page == "old.png" and rows == [] and expected == b"old"
        app._auxiliary_edits = store.AuxiliaryLineEdits([newer])
        if switch:
            app.current_page = "new.png"
            controller._saved_bytes = b"new"
        return b"verified"
    monkeypatch.setattr(ui, "publish_auxiliary_edit", publish)
    controller.delete_index(0)
    assert original.lines == [row]
    assert app._auxiliary_edits.lines == [newer]
    assert controller._saved_bytes == (b"new" if switch else b"old")
    assert controller._read_failed is not switch
    assert not redraws


def test_unconfirmed_publication_blocks_retry_until_reload(monkeypatch):
    app, controller, row, notices, redraws = editor()
    calls = []
    def publish(*args):
        calls.append(args)
        raise store.AuxiliaryPublicationUnconfirmed("injected")
    monkeypatch.setattr(ui, "publish_auxiliary_edit", publish)
    controller.delete_index(0)
    controller.delete_index(0)
    assert len(calls) == 1
    assert app._auxiliary_edits.lines == [row]
    assert controller._saved_bytes == b"old"
    assert controller._read_failed and not redraws
