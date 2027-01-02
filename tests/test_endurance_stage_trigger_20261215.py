"""Keep the full endurance workload while separating draft pushes from milestones."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/production-endurance.yml"


def test_workflow_keeps_explicit_milestone_and_review_events():
    source = WORKFLOW.read_text(encoding="utf-8")
    triggers = source.split("\npermissions:", 1)[0]
    match = re.search(r"^    types: \[(.*)\]$", triggers, re.M)
    assert match and set(match[1].split(", ")) == {
        "opened", "reopened", "synchronize", "ready_for_review", "labeled",
    }
    assert "  workflow_dispatch:" in triggers
    assert "    paths:" not in triggers
    assert "cancel-in-progress: false" in source
    assert "production-endurance-revision-${{ github.event.pull_request.head.sha || github.sha }}" in source
    assert "--endurance-minutes 120" in source
    assert "timeout-minutes: 165" in source
    assert "if: always()" in source


@pytest.mark.parametrize("event,action,draft,label,expected", [
    ("pull_request", "opened", True, "", False),
    ("pull_request", "synchronize", True, "production-endurance", False),
    ("pull_request", "reopened", True, "", False),
    ("pull_request", "labeled", True, "production-endurance", True),
    ("pull_request", "labeled", True, "unrelated", False),
    ("pull_request", "labeled", False, "unrelated", False),
    ("pull_request", "ready_for_review", False, "", True),
    ("pull_request", "synchronize", False, "", True),
    ("pull_request", "opened", False, "", True),
    ("pull_request", "reopened", False, "", True),
    ("workflow_dispatch", "", True, "", True),
    ("push", "", False, "", False),
])
def test_endurance_job_selection(event, action, draft, label, expected):
    source = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(r"^    if: >-\n((?:      .+\n)+)", source, re.M)
    assert match
    expression = " ".join(line.strip() for line in match[1].splitlines())
    # Translate only this fixed boolean expression; no external inputs are evaluated.
    assert expression == (
        "github.event_name == 'workflow_dispatch' || "
        "(github.event_name == 'pull_request' && "
        "((github.event.action == 'labeled' && github.event.label.name == 'production-endurance') || "
        "(github.event.action != 'labeled' && !github.event.pull_request.draft)))"
    )
    python_expr = re.sub(r"!(?!=)", "not ", expression.replace("||", "or").replace("&&", "and"))
    github = SimpleNamespace(event_name=event, event=SimpleNamespace(
        action=action, label=SimpleNamespace(name=label),
        pull_request=SimpleNamespace(draft=draft),
    ))
    assert eval(python_expr, {"__builtins__": {}}, {"github": github}) is expected
