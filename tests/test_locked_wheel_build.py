"""Verify isolated project wheel builds derive the backend hash from uv.lock."""
import copy
from pathlib import Path
import runpy
import tomllib

import pytest

ROOT = Path(__file__).resolve().parents[1]
module = runpy.run_path(str(ROOT / "scripts/build_locked_wheel.py"))
constraint = module["build_constraint"]


def inputs():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    row = next(row for row in lock["package"] if row["name"] == "setuptools")
    return project, {"package": [copy.deepcopy(row)]}


def test_constraint_uses_locked_universal_wheel():
    project, lock = inputs()
    row = lock["package"][0]
    wheel = next(w for w in row["wheels"] if w["url"].endswith("-py3-none-any.whl"))
    assert constraint(project, lock) == f"setuptools=={row['version']} --hash={wheel['hash']}\n"


@pytest.mark.parametrize("fault", ["missing", "duplicate", "registry", "hash", "wheel", "backend", "extra"])
def test_unreviewed_build_inputs_are_rejected(fault):
    project, lock = inputs()
    row = lock["package"][0]
    if fault == "missing":
        lock["package"].clear()
    elif fault == "duplicate":
        lock["package"].append(copy.deepcopy(row))
    elif fault == "registry":
        row["source"]["registry"] = "https://example.invalid/simple"
    elif fault == "hash":
        row["wheels"][0]["hash"] = "sha256:invalid"
    elif fault == "wheel":
        row["wheels"].clear()
    elif fault == "backend":
        project["build-system"]["build-backend"] = "other.backend"
    elif fault == "extra":
        project["build-system"]["requires"].append("unreviewed")
    with pytest.raises(ValueError):
        constraint(project, lock)


def test_all_explicit_workflow_wheel_builds_use_wrapper():
    for name in ("ci", "release", "navigation-memory-diagnostic", "production-endurance"):
        source = (ROOT / ".github/workflows" / f"{name}.yml").read_text(encoding="utf-8")
        assert "python scripts/build_locked_wheel.py" in source
        assert "run: uv build --wheel" not in source


def test_github_constraint_exports_fresh_file_with_exact_hash(tmp_path):
    project, lock = inputs()
    expected = constraint(project, lock)
    runner_temp = tmp_path / "runner temp"
    runner_temp.mkdir()
    github_env = tmp_path / "github.env"
    github_env.write_text("OTHER=value\n", encoding="utf-8")
    export = module["write_github_constraint"]
    first = export(expected, runner_temp, github_env)
    second = export(expected, runner_temp, github_env)
    assert first != second
    assert first.parent == second.parent == runner_temp.resolve()
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8") == expected
    assert github_env.read_text(encoding="utf-8").splitlines() == [
        "OTHER=value", f"UV_BUILD_CONSTRAINT={first}", f"UV_BUILD_CONSTRAINT={second}",
    ]


def test_locked_sync_workflows_export_constraint_before_install():
    for name, count in {
        "ci": 1, "release": 1, "navigation-memory-diagnostic": 1,
        "production-endurance": 1, "build-macos": 1, "ocr-platform-smoke": 2,
        "dependency-remediation-candidate": 2,
    }.items():
        source = (ROOT / ".github/workflows" / f"{name}.yml").read_text(encoding="utf-8")
        command = "python scripts/build_locked_wheel.py --github-env"
        assert source.count(command) == count
        # Every real install follows the export in its own step; the candidate
        # uses its downloaded/audited lock, not the development branch lock.
        lines = source.splitlines()
        installs = [i for i, line in enumerate(lines) if "run: uv sync --locked" in line]
        assert len(installs) == count
        for i in installs:
            assert command in "\n".join(lines[max(0, i - 4):i])
            if name == "dependency-remediation-candidate":
                assert "validate_dependency_candidate.py apply candidate" in "\n".join(lines[max(0, i - 7):i])


def test_filtered_workflows_include_shared_install_helpers():
    expected = {
        "dependency-remediation-candidate": ("pull_request",),
        "ocr-platform-smoke": ("pull_request", "push"),
        "navigation-memory-diagnostic": ("pull_request",),
    }
    for name, events in expected.items():
        source = (ROOT / ".github/workflows" / f"{name}.yml").read_text(encoding="utf-8")
        lines = source.splitlines()
        for event in events:
            start = lines.index(f"  {event}:")
            end = next(i for i in range(start + 1, len(lines))
                       if lines[i].strip() and not lines[i].startswith("    "))
            block = lines[start + 1:end]
            path_index = block.index("    paths:")
            paths = set()
            for line in block[path_index + 1:]:
                if not line.startswith("      - "):
                    break
                paths.add(line.removeprefix("      - ").strip("'\""))
            assert {"scripts/build_locked_wheel.py", "scripts/ci_install_ubuntu_packages.py"} <= paths, (name, event)
            if name == "navigation-memory-diagnostic":
                assert {"pyproject.toml", "uv.lock"} <= paths
