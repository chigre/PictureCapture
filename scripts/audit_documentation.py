"""Inventory tracked Markdown for review; never delete or modify source files."""
from __future__ import annotations

import argparse
import json
import posixpath
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

INLINE_LINK = re.compile(r"\]\((?:<([^>]+)>|([^\s)]+))(?:\s+[^)]*)?\)")
FENCE = re.compile(r"^\s{0,3}(\x60{3,}|~{3,})")
DATED = re.compile(r"(?:19|20)\d{6}")
OLD_REPO = "github.com/chigre/Picture_Capture/"


def review_markdown(root: Path, tracked: list[str]) -> dict:
    known = set(tracked)
    directories = {str(parent) for name in known for parent in PurePosixPath(name).parents}
    documents = sorted(name for name in known if name.lower().endswith(".md"))
    missing = []
    old_urls = []
    historical = []
    for name in documents:
        content = (root / name).read_text(encoding="utf-8")
        if name.startswith("docs/") and DATED.search(Path(name).stem):
            historical.append({"path": name, "lines": len(content.splitlines())})
        fence = None
        for number, line in enumerate(content.splitlines(), 1):
            marker = FENCE.match(line)
            if marker:
                token = marker.group(1)
                if fence is None:
                    fence = token
                elif token[0] == fence[0] and len(token) >= len(fence) and not line[marker.end():].strip():
                    fence = None
                continue
            if fence is not None:
                continue
            if OLD_REPO in line:
                old_urls.append({"path": name, "line": number})
            for match in INLINE_LINK.finditer(line):
                url = match.group(1) or match.group(2)
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url) or url.startswith(("/", "#")):
                    continue
                target = unquote(url.split("#", 1)[0].split("?", 1)[0])
                if not target:
                    continue
                normalized = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
                if normalized not in known and normalized not in directories:
                    missing.append({"path": name, "line": number, "target": normalized})
    # A dated filename alone is not a deletion decision. Record possible
    # references in source, tests, workflows, and documents (including
    # non-link text, code examples, and old pinned URLs).
    by_stem = {}
    for row in historical:
        by_stem.setdefault(PurePosixPath(row["path"]).stem, []).append(row["path"])
    references = {row["path"]: [] for row in historical}
    if by_stem:
        pattern = re.compile("|".join(re.escape(stem) for stem in sorted(by_stem, key=len, reverse=True)))
        for name in sorted(known):
            if PurePosixPath(name).suffix.lower() not in {
                ".md", ".py", ".json", ".toml", ".yaml", ".yml", ".txt",
                ".rst", ".sh", ".bat", ".command", ".ini", ".cfg", ".ps1",
            }:
                continue
            content = (root / name).read_text(encoding="utf-8", errors="replace")
            seen = set()
            for match in pattern.finditer(content):
                for target in by_stem[match.group(0)]:
                    if target != name and target not in seen:
                        references[target].append(name)
                        seen.add(target)
    return {
        "tracked_markdown_count": len(documents),
        "relative_inline_link_candidates": missing,
        "old_repository_url_candidates": old_urls,
        "dated_document_candidates": historical,
        "historical_document_reference_candidates": references,
        "limitations": "Heuristic inline Markdown links and literal filename/stem references in tracked text; no anchors, reference link resolution, remote checks, dynamic references, or deletion decisions.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode("utf-8").split("\0")
    report = review_markdown(root, [name for name in tracked if name])
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Markdown files reviewed:", report["tracked_markdown_count"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
