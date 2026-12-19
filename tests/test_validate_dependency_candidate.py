"""Candidate runtime jobs must fail closed before touching their checkout."""
import hashlib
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
    (candidate / "uv.lock").write_text('requires-python = "==3.13.*"\n[[package]]\nname = "sample"\nversion = "1.0"\nsource = { registry = "https://pypi.org/simple" }\n')
    (candidate / "dependency-audit.json").write_text(json.dumps({
        "status": "pass", "findings": [], "package_versions_checked": 1,
        "lock_sha256": hashlib.sha256((candidate / "uv.lock").read_bytes()).hexdigest(),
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


@pytest.mark.parametrize("change", ["same_count_version", "missing_digest", "wrong_digest"])
def test_seal_rejects_report_for_other_lock(artifact, change):
    candidate, checkout = artifact
    if change == "same_count_version":
        lock = candidate / "uv.lock"
        lock.write_text(lock.read_text().replace('version = "1.0"', 'version = "2.0"'))
    else:
        report = candidate / "dependency-audit.json"
        payload = json.loads(report.read_text())
        if change == "missing_digest":
            del payload["lock_sha256"]
        else:
            payload["lock_sha256"] = "0" * 64
        report.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="complete passing dependency audit"):
        seal_candidate(candidate, HEAD)
    assert not (candidate / "runtime-validation.json").exists()
    assert (checkout / "uv.lock").read_text() == "original"
