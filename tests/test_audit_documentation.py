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
