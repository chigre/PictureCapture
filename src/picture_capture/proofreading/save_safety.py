"""In-memory state protection for the main-canvas PDIC writer.

The persisted files are authoritative. Restore in-memory Entry and editor state
only when the relevant saved bytes remain unchanged after a write failure.
Never overwrite a changed file or claim cross-file OS atomicity.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any

import tkinter as tk

from ..io.formats import pdic_path
from .main_editor_sync import _editor_destroyed


def _bytes_or_absent(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _verified_same_disk_snapshot(app: Any, page, path, before) -> bool:
    """Only a successful byte readback may authorize an in-memory rollback.

    After an original PDIC writer error, a second readback can fail too.
    Never let that diagnostic I/O error mask the original exception or
    pretend that failed verification proves a pre-publication state.
    """
    if app.current_page != page:
        return False
    try:
        return _bytes_or_absent(path) == before
    except OSError:
        return False


def _active_editor_bindings(app: Any):
    live = {id(entry) for entry in app.entries}
    return tuple(
        (editor, entry) for editor, entry in app.__dict__.get("entry_editor_bindings", ())
        if id(entry) in live and not _editor_destroyed(editor)
    )


def _editor_state(app: Any):
    result = []
    for editor, entry in _active_editor_bindings(app):
        try:
            result.append((editor, entry, str(editor.get())))
        except (tk.TclError, RuntimeError, ValueError):
            pass
    return result


def _live_editors_unchanged(app: Any, saved) -> bool:
    """Only restore Tk state when no newer text or widget binding appeared."""
    bindings = _active_editor_bindings(app)
    if len(bindings) != len(saved):
        return False
    for (editor, entry), (old_editor, old_entry, text) in zip(bindings, saved):
        if editor is not old_editor or entry is not old_entry:
            return False
        try:
            if str(editor.get()) != text:
                return False
        except (tk.TclError, RuntimeError, ValueError):
            return False
    return True




def _restore_editor_state(items):
    for editor, _entry, value in items:
        try:
            if str(editor.get()) != value:
                editor.delete(0, "end")
                editor.insert(0, value)
        except (tk.TclError, RuntimeError, ValueError):
            pass


@contextmanager
def protect_app_pdic_commit(app: Any):
    """Rollback pre-publication mutations; quarantine ambiguous post-write errors."""
    page = app.current_page
    path = pdic_path(page)
    before = _bytes_or_absent(path)
    entries = tuple(app.entries)
    words = tuple((entry, str(entry.word)) for entry in entries)
    editors = _editor_state(app)
    try:
        yield
    except BaseException:
        disk_unchanged = _verified_same_disk_snapshot(app, page, path, before)
        if disk_unchanged and len(app.entries) == len(entries) and all(
            live is old and str(live.word) == word
            for live, (old, word) in zip(app.entries, words)
        ):
            # A rejected editor preflight did not mutate either model or disk.
            # Leave human input untouched and allow a normal retry.
            raise
        if disk_unchanged and _live_editors_unchanged(app, editors):
            app.entries[:] = entries
            for entry, word in words:
                entry.word = word
            _restore_editor_state(editors)
        else:
            # An exception after os.replace may still have committed new bytes.
            # Do not retry a stale deferred snapshot over an uncertain write.
            app.__dict__["_deferred_save_uncertain"] = True
        raise
