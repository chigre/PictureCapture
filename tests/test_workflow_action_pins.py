"""External workflow actions must use immutable full commit references."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def _workflow_files():
    root = ROOT / ".github/workflows"
    return sorted((*root.glob("*.yml"), *root.glob("*.yaml")))


def test_external_workflow_actions_are_pinned():
    workflows = _workflow_files()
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
    for workflow in _workflow_files():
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


def _block_step_options(lines, index, match):
    """Read the repository's block-style action inputs, not later steps."""
    indent = len(match.group(1)) + (2 if match.group(2) else 0)
    with_index = index + 1
    assert lines[with_index].strip() == "with:"
    assert len(lines[with_index]) - len(lines[with_index].lstrip()) == indent
    options = {}
    for line in lines[with_index + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        item = re.match(r"^\s+([\w-]+):\s*(.*?)\s*(?:\s+#.*)?$", line)
        if item:
            key, value = item.groups()
            assert key not in options
            options[key] = value.strip("'\"")
    return options


def test_workflow_download_and_archive_security_inputs():
    expected = {
        "actions/checkout": {"persist-credentials": "false"},
        "astral-sh/setup-uv": {
            "version": "0.13.5",
            "python-version": "3.13",
            "download-from-astral-mirror": "false",
            "require-checksums": "true",
            "prune-cache": "true",
        },
        "actions/upload-artifact": {"archive": "true"},
        "actions/download-artifact": {
            "digest-mismatch": "error",
            "skip-decompress": "false",
        },
    }
    seen = set()
    for workflow in _workflow_files():
        lines = workflow.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            match = re.match(r"^(\s*)(-\s*)?uses:\s*['\"]?([\w./-]+)@", line)
            if not match or match.group(3) not in expected:
                continue
            action = match.group(3)
            seen.add(action)
            options = _block_step_options(lines, index, match)
            for key, value in expected[action].items():
                assert options.get(key) == value, (workflow.name, index + 1, action, key)
    assert seen == set(expected)


def test_step_options_do_not_borrow_security_settings_from_next_step():
    lines = [
        "      - uses: actions/download-artifact@deadbeef",
        "        with:",
        "          name: first",
        "      - uses: actions/download-artifact@deadbeef",
        "        with:",
        "          digest-mismatch: error",
    ]
    match = re.match(r"^(\s*)(-\s*)?uses:\s*([\w./-]+)@", lines[0])
    assert _block_step_options(lines, 0, match) == {"name": "first"}
