"""Documentation audit is read-only and reports candidates, not deletion proof."""
import runpy
from pathlib import Path

audit = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/audit_documentation.py"))
review = audit["review_markdown"]


def test_relative_links_resolve_against_tracked_tree(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text("[ok](docs/guide.md#topic)\n[dir](docs)\n[missing](docs/gone.md)\n")
    guide = tmp_path / "docs/guide.md"
    guide.write_text("[root](../README.md)\n[remote](https://example.org)\n[anchor](#section)\n[local](local.md)\n")
    (tmp_path / "docs/local.md").write_text("untracked")
    report = review(tmp_path, ["README.md", "docs/guide.md"])
    assert report["tracked_markdown_count"] == 2
    assert report["relative_inline_link_candidates"] == [
        {"path": "README.md", "line": 3, "target": "docs/gone.md"},
        {"path": "docs/guide.md", "line": 4, "target": "docs/local.md"},
    ]


def test_historical_candidates_and_fenced_examples(tmp_path):
    (tmp_path / "docs").mkdir()
    path = tmp_path / "docs/report_20261215.md"
    source = "~~~md\n[example](nonexistent.md)\n~~~\n[old](https://github.com/chigre/Picture_Capture/releases)\n"
    path.write_text(source)
    report = review(tmp_path, ["docs/report_20261215.md"])
    assert report["relative_inline_link_candidates"] == []
    assert report["dated_document_candidates"] == [{"path": "docs/report_20261215.md", "lines": 4}]
    assert report["old_repository_url_candidates"] == [{"path": "docs/report_20261215.md", "line": 4}]
    assert path.read_text() == source


def test_historical_reference_candidates_include_source_and_tests(tmp_path):
    (tmp_path / "docs").mkdir()
    report = tmp_path / "docs/report_20261215.md"
    report.write_text("report_20261215 is this report")
    (tmp_path / "README.md").write_text("[history](docs/report_20261215.md)")
    (tmp_path / "test_source.py").write_text('filename = "report_20261215.md"')
    (tmp_path / "workflow.yml").write_text("report: report_20261215")
    result = review(tmp_path, ["docs/report_20261215.md", "README.md", "test_source.py", "workflow.yml"])
    assert result["historical_document_reference_candidates"] == {
        "docs/report_20261215.md": ["README.md", "test_source.py", "workflow.yml"],
    }


def test_overlapping_historical_stems_are_all_reported_once(tmp_path):
    names = ["docs/report_20261215.md", "docs/prefix_report_20261215_extra.md",
             "docs/extra/report_20261215.md", "README.md"]
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("prefix_report_20261215_extra " * 2 if name == "README.md" else "history")
    result = review(tmp_path, names)
    assert result["historical_document_reference_candidates"] == {
        name: ["README.md"] for name in names if name.startswith("docs/")
    }
