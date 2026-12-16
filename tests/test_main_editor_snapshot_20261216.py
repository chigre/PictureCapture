"""Main editor collection is staged and failed publication remains retryable."""
from types import SimpleNamespace
import tkinter as tk

import pytest

from picture_capture.ui.main_pdic_persistence import _sync_entry_editor_texts
from picture_capture.proofreading.save_safety import protect_app_pdic_commit
from picture_capture.io.formats import pdic_path


class Editor:
    def __init__(self, text, *, exists=True, error=None):
        self.text = text
        self.exists = exists
        self.error = error

    def winfo_exists(self):
        return self.exists

    def get(self):
        if self.error:
            raise self.error("private path")
        return self.text

    def delete(self, *_):
        self.text = ""

    def insert(self, _, text):
        self.text = text


def sync(app):
    _sync_entry_editor_texts(app, deps={"tk": tk})


def case(tmp_path, bindings):
    a, b = SimpleNamespace(word="甲"), SimpleNamespace(word="乙")
    app = SimpleNamespace(current_page=tmp_path / "001.png", entries=[a, b],
                          entry_editor_bindings=bindings(a, b))
    pdic_path(app.current_page).write_bytes(b"before")
    return app, a, b


@pytest.mark.parametrize("error", [tk.TclError, RuntimeError, ValueError])
@pytest.mark.parametrize("guarded", [False, True])
def test_unreadable_live_editor_does_not_partially_update_and_can_retry(tmp_path, error, guarded):
    first, second = Editor("新甲"), Editor("新乙", error=error)
    app, a, b = case(tmp_path, lambda a, b: [(first, a), (second, b)])
    with pytest.raises(RuntimeError, match="暂不可读取"):
        if guarded:
            with protect_app_pdic_commit(app):
                sync(app)
        else:
            sync(app)
    assert (a.word, b.word) == ("甲", "乙")
    assert not getattr(app, "_deferred_save_uncertain", False)
    second.error = None
    with protect_app_pdic_commit(app):
        sync(app)
    assert (a.word, b.word) == ("新甲", "新乙")


@pytest.mark.parametrize("reverse", [False, True])
def test_clean_duplicate_cannot_overwrite_human_edit(tmp_path, reverse):
    old, new = Editor("甲"), Editor("新甲")
    app, a, b = case(tmp_path, lambda a, b: [(old, a), (new, a)][::(-1 if reverse else 1)])
    sync(app)
    assert a.word == "新甲"
    assert b.word == "乙"


def test_conflicting_duplicate_does_not_change_other_rows(tmp_path):
    app, a, b = case(tmp_path, lambda a, b: [(Editor("新乙"), b), (Editor("一"), a), (Editor("二"), a)])
    with pytest.raises(RuntimeError, match="不同人工输入"):
        with protect_app_pdic_commit(app):
            sync(app)
    assert (a.word, b.word) == ("甲", "乙")
    assert not getattr(app, "_deferred_save_uncertain", False)


@pytest.mark.parametrize("inactive", [False, True])
def test_stale_binding_does_not_prevent_verified_rollback(tmp_path, inactive):
    live = Editor("新甲")
    stale = Editor("旧", exists=inactive, error=tk.TclError)
    app, a, b = case(tmp_path, lambda a, b: [(live, a), (stale, SimpleNamespace(word="旧") if inactive else a)])
    with pytest.raises(OSError, match="disk full"):
        with protect_app_pdic_commit(app):
            sync(app)
            assert a.word == "新甲"
            raise OSError("disk full")
    assert a.word == "甲" and live.get() == "新甲"
    assert not getattr(app, "_deferred_save_uncertain", False)


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("published", [False, True])
def test_interrupt_before_or_after_write_uses_same_recovery_rules(tmp_path, error, published):
    app, a, b = case(tmp_path, lambda a, b: [(Editor("新甲"), a)])
    disk = pdic_path(app.current_page)
    with pytest.raises(error):
        with protect_app_pdic_commit(app):
            sync(app)
            if published:
                disk.write_bytes(b"after")
            raise error("interrupted")
    assert a.word == ("新甲" if published else "甲")
    assert disk.read_bytes() == (b"after" if published else b"before")
    assert bool(getattr(app, "_deferred_save_uncertain", False)) is published


def test_newer_input_is_preserved_when_model_has_not_changed(tmp_path):
    editor = Editor("甲")
    app, a, b = case(tmp_path, lambda a, b: [(editor, a)])
    with pytest.raises(OSError):
        with protect_app_pdic_commit(app):
            editor.text = "最新人工输入"
            raise OSError("disk full")
    assert a.word == "甲" and editor.get() == "最新人工输入"
    assert not getattr(app, "_deferred_save_uncertain", False)


def test_newer_input_with_speculative_model_change_remains_quarantined(tmp_path):
    editor = Editor("新甲")
    app, a, b = case(tmp_path, lambda a, b: [(editor, a)])
    with pytest.raises(OSError):
        with protect_app_pdic_commit(app):
            sync(app)
            editor.text = "最新人工输入"
            raise OSError("disk full")
    assert a.word == "新甲" and editor.get() == "最新人工输入"
    assert app._deferred_save_uncertain
