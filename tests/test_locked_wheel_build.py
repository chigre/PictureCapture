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
