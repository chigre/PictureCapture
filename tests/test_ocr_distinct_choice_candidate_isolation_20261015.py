"""OCR text choices must represent distinct valid alternatives.

The 'single-line OCR drawing candidate' checkbox remains a separate
detection-review setting; this regression forbids substituting a disabled
checkbox on an already-saved PDIC entry. No patient/scan pixels needed.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.proofreading.text_helpers import (
    _candidate_choice_rows, _has_distinct_ocr_alternatives,
)


@pytest.mark.parametrize(("candidate", "available"), [
    (None, False),
    ({}, False),
    ({"word": ""}, False),
    ({"word": "甲"}, False),
    ({"paddle": {"lemma": "甲"}, "word": "甲"}, False),
    ({"paddle": {"lemma": " 甲 "}, "word": "甲 "}, False),
    ({"paddle": {"lemma": "甲"}, "lens": {"lemma": "甲"}, "word": "甲"}, False),
    ({"paddle": {"lemma": ""}, "tesseract": {}, "word": "甲"}, False),
    ({"paddle": {"lemma": "甲"}, "tesseract": {"lemma": "乙"}, "word": "甲"}, True),
    ({"paddle": {"lemma": "甲"}, "lens": {"lemma": "乙"}, "word": "乙"}, True),
    ({"paddle": {"lemma": "甲"}, "word": "乙"}, False),
    ({"paddle": {"lemma": "甲"}, "tesseract": {"lemma": "甲"}, "word": "乙"}, False),
])
def test_choices_really_have_distinct_nonempty_text(candidate, available):
    assert _has_distinct_ocr_alternatives(candidate) is available


def test_duplicate_fusion_result_is_retained_only_when_other_real_choice_exists():
    candidate = {
        "paddle": {"lemma": "甲", "confidence": 0.93},
        "tesseract": {"lemma": "乙", "confidence": 0.71},
        "word": "甲",
    }
    assert _has_distinct_ocr_alternatives(candidate)
    rows = _candidate_choice_rows(candidate)
    assert [v[2] for v in rows] == ["甲", "乙", "甲"]
    assert rows[-1][-1] is True


def test_main_menu_guard_and_drawing_checkbox_semantics_are_separate():
    src = Path(__file__).resolve().parents[1] / "src" / "picture_capture"
    shell = (src / "ui/main_entry_actions.py").read_text(encoding="utf-8")
    ui = (src / "ui" / "entry_overlay_builder.py").read_text(encoding="utf-8")
    menu_method = shell.split("def _create_main_ocr_menu(", 1)[1].split(
        "\ndef update_entry(", 1,
    )[0]
    assert "if not _has_distinct_ocr_alternatives(candidate) or not rows:" in menu_method
    assert 'tk.Checkbutton(' not in ui
    assert 'text="候选"' not in ui
    assert 'ocr_x = marker_right_screen_x' in ui
    assert 'ocr_anchor = "nw"' in ui
    assert 'paddle_show_candidate_checkboxes' not in ui


@pytest.mark.parametrize("enabled", [False, True])
def test_main_ocr_menu_candidate_lookup_is_conditional_and_forwards_exact_objects(enabled):
    import ast
    from picture_capture.ui import entry_overlay_builder as owner
    tree = ast.parse(Path(owner.__file__).read_text(encoding="utf-8"))
    method = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "draw_entry_overlay")
    expression = next(node.value for node in ast.walk(method)
                      if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == "ocr_menu"
                              for t in node.targets))
    entry, editor, candidate, menu = object(), object(), object(), object()
    calls = []

    class App:
        def _main_ocr_review_option_enabled(self, name):
            calls.append(("option", name))
            return enabled
        def _candidate_for_entry(self, actual_entry):
            calls.append(("lookup", actual_entry))
            return candidate
        def _create_main_ocr_menu(self, actual_entry, actual_editor, actual_candidate):
            calls.append(("menu", actual_entry, actual_editor, actual_candidate))
            return menu

    result = eval(compile(ast.Expression(expression), "<menu>", "eval"),
                  {"self": App(), "entry": entry, "editor": editor})
    expected = [("option", "review_main_show_ocr_choices")]
    if enabled:
        expected += [("lookup", entry), ("menu", entry, editor, candidate)]
    assert calls == expected
    assert result is (menu if enabled else None)


def test_candidate_streaming_min_preserves_id_ties_and_missing_coordinates():
    from picture_capture.ui import main_entry_actions as owner
    entry = SimpleNamespace(candidate_id="", x=100, y=200)
    first = {"candidate_id": "first", "source_x": 110, "source_y": 200}
    second = {"candidate_id": "second", "source_x": 100, "source_y": 201}
    invalid = {"source_x": "bad", "source_y": 200}
    app = SimpleNamespace(ocr_review_candidates=[invalid, first, second],
                          _quick_geometry_value=lambda _: 20)
    assert owner._candidate_for_entry(app, None, entry) is first
    entry.candidate_id = "second"
    assert owner._candidate_for_entry(app, None, entry) is second
    entry.candidate_id = ""
    implicit = {"candidate_id": "implicit"}
    app.ocr_review_candidates.append(implicit)
    assert owner._candidate_for_entry(app, None, entry) is implicit


def test_wordlist_render_reuses_presence_only_during_current_redraw(tmp_path):
    from picture_capture.ui import main_entry_actions as owner
    wordlist = tmp_path / "wordslist.txt"
    wordlist.write_text("known", encoding="utf-8")
    calls = []
    def resolve(root, path):
        calls.append((root, path))
        return wordlist
    deps = SimpleNamespace(resolve_wordslist_path=resolve)
    app = SimpleNamespace(project=SimpleNamespace(root=tmp_path),
                          settings=SimpleNamespace(wordslist_path="wordslist.txt",
                                                   main_entry_default_color="white"),
                          _project_words={"known"},
                          _main_ocr_review_option_enabled=lambda _: False)
    known, unknown = SimpleNamespace(word="known"), SimpleNamespace(word="unknown")
    with owner.wordlist_render_scope():
        for _ in range(100):
            assert owner._entry_overlay_style(app, deps, known)[1:] == ("#b0b0b0", 1)
            assert owner._entry_overlay_style(app, deps, unknown)[1:] == ("#d32f2f", 2)
        assert len(calls) == 1
    wordlist.unlink()
    with owner.wordlist_render_scope():
        assert owner._entry_overlay_style(app, deps, unknown)[1:] == ("#c7c7c7", 1)
    assert len(calls) == 2
