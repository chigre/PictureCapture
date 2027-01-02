"""Malformed optional OCR proposals cannot make ordinary editors unusable."""
from types import SimpleNamespace

from picture_capture.models import Entry
from picture_capture.proofreading import text_helpers
from picture_capture.ui import main_entry_actions
from picture_capture.ui.controllers.review import ReviewController


def test_main_and_focused_lookup_skip_nonfinite_proposal_coordinates():
    bad = {"candidate_id": "broken", "source_x": float("inf"), "source_y": 20}
    good = {"candidate_id": "valid", "source_x": 10, "source_y": 20}
    rows = [bad, good]
    app = SimpleNamespace(ocr_review_candidates=rows, _quick_geometry_value=lambda _: 20)
    entry = Entry("啁𠯩", 10, 20)
    assert main_entry_actions._candidate_for_entry(app, None, entry) is good
    assert text_helpers._candidate_for_entry_from_list(entry, rows, y_tolerance=10) is good
    # An exact but invalid identity cannot be replaced by a neighboring row.
    entry.candidate_id = "broken"
    assert main_entry_actions._candidate_for_entry(app, None, entry) is None
    assert text_helpers._candidate_for_entry_from_list(entry, rows, y_tolerance=10) is None
    assert app.ocr_review_candidates == [bad, good]  # no hidden removal of IDs


def test_ocr_engine_choice_rows_ignore_invalid_optional_engine_object():
    candidate = {"paddle": ["malformed"], "tesseract": {"lemma": "啁"},
                 "lens": {"lemma": "𠯩", "confidence": 10**400}, "word": "啁𠯩"}
    rows = text_helpers._candidate_choice_rows(candidate)
    assert [(r[0], r[2], r[3]) for r in rows] == [
        ("tesseract", "啁", None), ("lens", "𠯩", None), ("fusion", "啁𠯩", None),
    ]


def test_invalid_proposal_cannot_be_selected_or_scrolled_by_coordinate():
    bad = {"candidate_id": "bad", "source_x": float("inf"), "source_y": 20}
    app = SimpleNamespace(entries=[Entry("word", 10, 20, candidate_id="bad")], image=True,
                          canvas=SimpleNamespace(yview_moveto=lambda *_: (_ for _ in ()).throw(
                              AssertionError("invalid diagnostic must not scroll"))))
    c = ReviewController(app)
    assert not c.candidate_is_selected(bad)
    c.jump_to_review_candidate(bad)


def test_nonfinite_confidence_is_unknown_not_misleading_numeric_label():
    candidate = {"paddle": {"lemma": "啁", "confidence": "inf"},
                 "tesseract": {"lemma": "𠯩", "confidence": float("nan")},
                 "lens": {"lemma": "啁𠯩", "confidence": "0.76"},
                 "word": "啁𠯩"}
    rows = text_helpers._candidate_choice_rows(candidate)
    assert [r[3] for r in rows] == [None, None, .76, None]
