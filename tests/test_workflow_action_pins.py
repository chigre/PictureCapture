"""External workflow actions must use immutable full commit references."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def test_external_workflow_actions_are_pinned():
    workflows = sorted((ROOT / ".github/workflows").glob("*.yml"))
    assert workflows
    found = 0
    for workflow in workflows:
        for line in workflow.read_text(encoding="utf-8").splitlines():
            match = re.match(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", line)
            if not match:
                continue
            reference = match.group(1).strip("'\"")
            if reference.startswith("./"):
                continue
            found += 1
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", reference), (workflow.name, reference)
    assert found > 0


def test_checkout_never_persists_credentials():
    for workflow in sorted((ROOT / ".github/workflows").glob("*.yml")):
        lines = workflow.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            match = re.match(r"^(\s*)(-\s*)?uses:\s*actions/checkout@", line)
            if not match:
                continue
            step_indent = len(match.group(1)) + (2 if match.group(2) else 0)
            options = []
            for following in lines[index + 1:]:
                if not following.strip() or following.lstrip().startswith("#"):
                    continue
                indent = len(following) - len(following.lstrip())
                if indent <= step_indent:
                    if indent < step_indent or following.strip() != "with:":
                        break
                options.append(following.strip())
            assert "with:" in options and "persist-credentials: false" in options, (workflow.name, index + 1)
