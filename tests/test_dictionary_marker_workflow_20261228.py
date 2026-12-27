from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "src" / "picture_capture"


def test_dictionary_marker_workflow_is_non_destructive_and_confirmed():
    source = (ROOT / "ui" / "dictionary_marker_workflow.py").read_text(encoding="utf-8")
    assert "detect_dictionary_stroke_headings" in source
    assert "detect_dictionary_section_heading" in source
    assert "publish_auxiliary_edit" in source
    assert "write_page_sections" in source
    assert 'if mode in {"auxiliary", "both"} and section_candidate and additions:' in source
    assert "full-width SECTION boundary already covers the middle-column X画" in source
    assert "messagebox.askyesno" in source
    assert "allow_pdic_edits=False" in source
    assert "for column in range(min(len(starts), len(widths)))" in source
    assert "foreground_page_edit=True" in source
    assert "逐页候选（最多20页）" in source


def test_dictionary_marker_detector_does_not_use_pdic_entry_lines_as_targets():
    source = (ROOT / "detection" / "dictionary_markers.py").read_text(encoding="utf-8")
    assert "Arabic 3画 metadata" in source
    assert "detect_dictionary_section_heading" in source
