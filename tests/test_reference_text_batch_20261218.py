"""Native reference window batching retains exact text and tag boundaries."""
from types import SimpleNamespace
import tkinter as tk

import pytest

from picture_capture.ui import review_workspace_workflow as owner


def _legacy_rows(view, words):
    view.word_selected_local_index = None
    widget = view.word_list
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    digits = max(1, len(str(len(words))))
    for offset, index in enumerate(view.word_window_indices):
        widget.insert("end", f"{index + 1:>{digits}}", ("wordslist_number",))
        widget.insert("end", f"  {words[index]}", ("wordslist_word",))
        if offset + 1 < len(view.word_window_indices):
            widget.insert("end", "\n")
    widget.configure(state="disabled")


@pytest.mark.parametrize("indices", [[], [0], [2, 3, 4], list(range(301, 502))])
def test_native_reference_text_and_tags_match_legacy(create_native_tk, indices):
    root = create_native_tk()
    try:
        root.withdraw()
        words = ["字", "", "啁𠯩", "a b\t{[set x 1]};$v\\", "line\nnext", " e\u0301 "] * 100
        views = [SimpleNamespace(word_list=tk.Text(root, undo=False), word_window_indices=indices,
                                 word_selected_local_index=5) for _ in range(2)]
        for view in views:
            widget = view.word_list
            widget.tag_configure("wordslist_number", foreground="gray")
            widget.tag_configure("wordslist_word", foreground="black")
            widget.tag_configure("wordslist_target", background="yellow")
            widget.insert("1.0", "old", ("wordslist_target",))
            widget.configure(state="disabled")
        for _ in range(2):
            _legacy_rows(views[0], words)
            owner._render_word_list_rows(views[1], SimpleNamespace(tk=tk), words)
            first, second = (view.word_list for view in views)
            assert first.get("1.0", "end") == second.get("1.0", "end")
            for tag in ("wordslist_number", "wordslist_word", "wordslist_target", "sel"):
                assert first.tag_ranges(tag) == second.tag_ranges(tag)
            for view in views:
                assert view.word_selected_local_index is None
                assert str(view.word_list.cget("state")) == "disabled"
                if indices:
                    view.word_list.tag_add("wordslist_target", "1.0", "1.end")
        assert not root.tk.call("info", "exists", "x")
    finally:
        root.destroy()


def test_native_reference_uses_one_insert_for_all_segments(create_native_tk):
    root = create_native_tk()
    try:
        root.withdraw()
        widget = tk.Text(root)
        calls = []
        command = root.register(lambda *args: calls.append(args) or "")
        root.tk.call("trace", "add", "execution", widget._w, "enter", command)
        try:
            view = SimpleNamespace(word_list=widget, word_window_indices=list(range(201)))
            owner._render_word_list_rows(view, SimpleNamespace(tk=tk), ["字"] * 201)
        finally:
            root.tk.call("trace", "remove", "execution", widget._w, "enter", command)
            root.deletecommand(command)
        inserts = [entry for entry in calls if root.tk.splitlist(entry[0])[1] == "insert"]
        assert len(inserts) == 1
        assert len(widget.tag_ranges("wordslist_number")) == 402
        assert len(widget.tag_ranges("wordslist_word")) == 402
    finally:
        root.destroy()


def test_custom_insert_retains_original_call_contract():
    calls = []
    widget = SimpleNamespace(configure=lambda **kw: calls.append(("configure", kw)),
                             delete=lambda *args: calls.append(("delete", args)),
                             insert=lambda *args: calls.append(("insert", args)))
    view = SimpleNamespace(word_list=widget, word_window_indices=[0, 1])
    owner._render_word_list_rows(view, SimpleNamespace(tk=tk), ["字", "word"])
    assert calls == [("configure", {"state": "normal"}), ("delete", ("1.0", "end")),
                     ("insert", ("end", "1", ("wordslist_number",))),
                     ("insert", ("end", "  字", ("wordslist_word",))),
                     ("insert", ("end", "\n")),
                     ("insert", ("end", "2", ("wordslist_number",))),
                     ("insert", ("end", "  word", ("wordslist_word",))),
                     ("configure", {"state": "disabled"})]
