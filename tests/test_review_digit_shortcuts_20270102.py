"""Digit shortcuts may never modify a Review word on a refresh or navigation."""
from types import SimpleNamespace
import tkinter as tk

import pytest

from picture_capture.ui.review_entry_actions import on_key
from picture_capture.ui.focused_filter_workflow import _on_filter_key


def _review(root, initial):
    variable = tk.StringVar(root, value=initial)
    editor = tk.Entry(root, textvariable=variable)
    editor.pack()
    editor.icursor("end")
    writes = []
    variable.trace_add("write", lambda *_: writes.append(variable.get()))
    def noop(*args):
        pass
    review = SimpleNamespace(
        replace_digits=tk.BooleanVar(root, value=True),
        DIGIT_KEYS="1234567890",
        digit_map_vars=[tk.StringVar(root, value=c) for c in "áéíóúãçñõü"],
        editors=[editor], vars=[variable], active_index=0,
        filter_editors=[editor], filter_vars=[variable],
        parent=SimpleNamespace(project=None),
        _set_editor_membership_color=noop, _refresh_simplified_for_index=noop,
        _refresh_editor_ocr_compare=noop, _refresh_ocr_similarity_colors=noop,
        _refresh_cc_simplified_comparison=noop, locate_reference_word=noop,
        _schedule_network_lookup=noop, _set_filter_active=noop,
        _commit_filter_editor_value=noop,
    )
    return review, editor, variable, writes


@pytest.mark.parametrize("callback", [on_key, _on_filter_key])
@pytest.mark.parametrize("char", ["", "1"])
def test_release_without_insert_is_read_only(create_native_tk, callback, char):
    root = create_native_tk()
    try:
        review, editor, variable, writes = _review(root, "啁𠯩尾")
        callback(review, None, SimpleNamespace(char=char), 0)
        assert variable.get() == "啁𠯩尾"
        assert writes == []
    finally:
        root.destroy()


@pytest.mark.parametrize("callback", [on_key, _on_filter_key])
@pytest.mark.parametrize("scenario", ["middle", "selection", "disabled-map", "guarded", "release-only", "empty-map", "rare-map"])
def test_native_digit_delivery_is_one_logical_edit(create_native_tk, callback, scenario):
    from picture_capture.ui.review_digit_shortcut import bind_review_digit_shortcut
    from picture_capture.ui.widgets.headword_delete import bind_headword_keyboard

    root = create_native_tk()
    try:
        initial = "啁𠯩尾"
        review, editor, variable, writes = _review(root, initial)
        root.update()
        editor.focus_force()
        root.update()
        assert root.focus_get() is editor
        def length(text):
            return int(root.tk.call("string", "length", text))
        editor.icursor(length("啁𠯩"))
        if scenario == "selection":
            editor.selection_range(length("啁"), length("啁𠯩"))
        if scenario == "disabled-map":
            review.replace_digits.set(False)
        if scenario == "empty-map":
            review.digit_map_vars[0].set("")
        if scenario == "rare-map":
            review.digit_map_vars[0].set("𠀋é")
        guarded = callback is on_key or scenario == "guarded"
        if guarded:
            bind_headword_keyboard(editor, lambda event: "break" if scenario == "guarded" else None)
        bind_review_digit_shortcut(review, editor, variable, append=guarded)
        editor.bind("<KeyRelease>", lambda event: callback(review, None, event, 0))
        writes.clear()
        if scenario != "release-only":
            editor.event_generate("<KeyPress>", keysym="1")
            root.update()
        editor.event_generate("<KeyRelease>", keysym="1")
        root.update()
        expected = {
            "middle": "啁𠯩á尾", "selection": "啁á尾",
            "disabled-map": "啁𠯩1尾", "empty-map": "啁𠯩1尾",
            "guarded": initial, "release-only": initial, "rare-map": "啁𠯩𠀋é尾",
        }[scenario]
        assert variable.get() == expected
        assert editor.get() == expected
        assert writes == ([] if expected == initial else [expected])
        if expected != initial:
            assert editor.index("insert") == length(expected[:-1])
        # Subsequent non-printing release must not alter any saved draft.
        editor.event_generate("<KeyRelease>", keysym="Left")
        root.update()
        assert variable.get() == expected
        assert writes == ([] if expected == initial else [expected])
    finally:
        root.destroy()


def test_real_review_digit_save_and_focused_save_reopen(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA",
                                         "LOCALAPPDATA", "XDG_CONFIG_HOME",
                                         "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
                            env=env, capture_output=True, text=True, timeout=90)
    if result.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(result.stderr.strip())
    assert result.returncode == 0, result.stdout + result.stderr


def _exercise_project(tmp_path):
    import sys
    from time import monotonic, sleep
    from PIL import Image, ImageDraw
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    project = (tmp_path / "dictionary").resolve()
    project.mkdir()
    page = project / "001.png"
    with Image.new("RGB", (640, 460), "white") as image:
        draw = ImageDraw.Draw(image)
        for y in (75, 180):
            draw.rectangle((70, y, 210, y + 12), fill="black")
        image.save(page)
    original_scan = page.read_bytes()
    ensure_project_storage(project, __version__)
    AppSettings(columns=1, column_width=500).to_json(settings_path(project))
    assert write_pdic(pdic_path(page), [Entry("啁𠯩尾", 80, 76),
                                       Entry("第二", 85, 182)], 640, ("001", "@", "@"))
    module = build_application()
    try:
        app = module.PictureCaptureApp()
    except tk.TclError as error:
        if sys.platform.startswith("linux") and ("no display" in str(error).lower()
                                                  or "couldn't connect to display" in str(error).lower()):
            print(error, file=sys.stderr)
            return 77
        raise
    errors = []
    app.report_callback_exception = lambda *args: errors.append(args)

    def wait(predicate):
        deadline = monotonic() + 22
        while monotonic() < deadline:
            app.update()
            assert not errors, errors
            if predicate():
                return
            sleep(.02)
        raise AssertionError(f"wait timeout: {app.status_var.get()}")

    def rows():
        return [(row.word, row.x, row.y) for row in read_pdic(pdic_path(page))]

    def key(editor, keysym, *, release_only=False):
        editor.focus_force()
        app.update()
        assert app.focus_get() is editor
        if not release_only:
            editor.event_generate("<KeyPress>", keysym=keysym)
        editor.event_generate("<KeyRelease>", keysym=keysym)
        app.update()
        assert not errors, errors

    try:
        app._load_project(project)
        wait(lambda: app.current_page == page and app.image is not None)
        app.autosave_var.set(False)
        app.toggle_autosave()
        app.open_review()
        review = app.review_window
        wait(lambda: len(review.editors) == 2 and review._rendered_page_stem == page.stem)
        review.replace_digits.set(True)
        review.digit_map_vars[0].set("á")
        editor = review.editors[0]
        editor.icursor(int(app.tk.call("string", "length", "啁𠯩")))
        key(editor, "1")
        key(editor, "Left", release_only=True)
        expected = "啁𠯩á尾"
        assert review.vars[0].get() == expected
        assert next(w.get() for w, row in app.entry_editor_bindings if row.x == 80) == expected
        assert review.save() is True
        assert rows() == [(expected, 80, 76), ("第二", 85, 182)]

        # Real focused scan, crop preparation, row painter and asynchronous
        # save through the owned page/XY target.
        review.review_mode_var.set("filter")
        review.focused_page_range_var.set("1")
        review.focused_include_mismatch_var.set(False)
        review.focused_include_characters_var.set(True)
        review.focused_exclude_single_var.set(False)
        review.focused_exclude_reference_var.set(False)
        review.focused_characters_var.set("啁")
        review.run_focused_filter()
        wait(lambda: review._filter_rows_active and len(review.filter_editors) == 1)
        editor = review.filter_editors[0]
        editor.icursor("end")
        review.digit_map_vars[1].set("𠀋é")
        key(editor, "2")
        key(editor, "Left", release_only=True)
        expected += "𠀋é"
        assert review.filter_vars[0].get() == expected
        review._flush_focused_changes_now()
        wait(lambda: not review._filter_pending_changes and not review._filter_save_running)
        assert rows() == [(expected, 80, 76), ("第二", 85, 182)]
        assert page.read_bytes() == original_scan
        review._close_review()
        wait(lambda: app.review_window is None)
        app.open_review()
        reopened = app.review_window
        wait(lambda: len(reopened.editors) == 2 and reopened._rendered_page_stem == page.stem)
        assert [var.get() for var in reopened.vars] == [expected, "第二"]
        app.on_close()
        assert rows() == [(expected, 80, 76), ("第二", 85, 182)]
        assert page.read_bytes() == original_scan
    except BaseException:
        app.destroy()
        raise
    return 0


if __name__ == "__main__":
    import sys
    from pathlib import Path
    raise SystemExit(_exercise_project(Path(sys.argv[1])))
