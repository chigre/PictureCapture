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
