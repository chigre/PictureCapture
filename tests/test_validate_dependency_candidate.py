"""Candidate runtime jobs must fail closed before touching their checkout."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from validate_dependency_candidate import apply_candidate, seal_candidate

HEAD = "a" * 40


@pytest.fixture
def artifact(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "source-head.txt").write_text(HEAD + "\n")
    (candidate / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.13,<3.14"\n')
    (candidate / "uv.lock").write_text('requires-python = ">=3.13, <3.14"\n[[package]]\nname = "sample"\nversion = "1.0"\nsource = { registry = "https://pypi.org/simple" }\n')
    (candidate / "dependency-audit.json").write_text(json.dumps({
        "status": "pass", "findings": [], "package_versions_checked": 1,
    }))
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    for name in ("pyproject.toml", "uv.lock"):
        (checkout / name).write_text("original")
    return candidate, checkout


def test_sealed_candidate_applies_exact_bytes(artifact):
    candidate, checkout = artifact
    assert seal_candidate(candidate, HEAD) == apply_candidate(candidate, checkout, HEAD)
    for name in ("pyproject.toml", "uv.lock"):
        assert (checkout / name).read_bytes() == (candidate / name).read_bytes()


@pytest.mark.parametrize("failure", ["stale", "findings", "count", "floor", "tampered", "unsealed", "missing"])
def test_invalid_candidate_never_replaces_checkout(artifact, failure):
    candidate, checkout = artifact
    if failure != "unsealed":
        seal_candidate(candidate, HEAD)
    if failure == "findings":
        (candidate / "dependency-audit.json").write_text('{"status":"findings","findings":[{}],"package_versions_checked":1}')
    elif failure == "count":
        (candidate / "dependency-audit.json").write_text('{"status":"pass","findings":[],"package_versions_checked":2}')
    elif failure == "floor":
        (candidate / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.10,<3.14"\n')
    elif failure == "tampered":
        with (candidate / "uv.lock").open("a") as stream:
            stream.write("\n# edited after audit\n")
    elif failure == "missing":
        (candidate / "uv.lock").unlink()
    with pytest.raises((ValueError, OSError)):
        apply_candidate(candidate, checkout, "b" * 40 if failure == "stale" else HEAD)
    for name in ("pyproject.toml", "uv.lock"):
        assert (checkout / name).read_text() == "original"
