from pathlib import Path
import importlib.util
import json

from PIL import Image
import pytest


SPEC = importlib.util.spec_from_file_location(
    "dictionary_page_audit", Path(__file__).resolve().parents[1] / "scripts/audit_dictionary_pages.py",
)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def test_whole_page_audit_reports_errors_and_never_edits_source(tmp_path):
    project = tmp_path / "dictionary"
    project.mkdir()
    for name in ("page10.png", "page2.png", "page1.png"):
        with Image.new("RGB", (120, 160), "white") as image:
            image.save(project / name)
    (project / "page1.pdic").write_text("<词>#10#20\n字#10#20\n#200#20\n", encoding="utf-8")
    (project / "page2.pdic").write_text("bad row\n", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in project.iterdir()}
    output = tmp_path / "report"
    report = audit.prepare(project, output, limit=3, split="development", transform="identity")
    assert [r["page"] for r in report["page_results"]] == ["page1.png", "page2.png", "page10.png"]
    first = report["page_results"][0]
    assert (first["saved_markers"], first["duplicate_coordinates"], first["out_of_bounds"], first["blank_words"]) == (3, 1, 1, 1)
    assert report["prepared_pages"] == 3
    assert report["pages_with_errors"] == 2
    assert report["human_reviewed_pages"] == 0
    assert all(r["review_status"] == "unreviewed" for r in report["page_results"])
    assert "&lt;词&gt;" in (output / "0001.html").read_text(encoding="utf-8")
    reference = json.loads((output / "0001_reference.json").read_text(encoding="utf-8"))
    assert not reference["complete_page_reviewed"] and not reference["markers"]
    assert before == {p.name: p.read_bytes() for p in project.iterdir()}
    with pytest.raises(FileExistsError):
        audit.prepare(project, output, limit=3, split="development", transform="identity")
    with pytest.raises(ValueError):
        audit.prepare(project, project / "report", limit=3, split="development", transform="identity")
