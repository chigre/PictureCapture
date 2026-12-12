"""Bind an audited experimental lock to its source before isolated runtime checks."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 regression suite
    import tomli as tomllib

from audit_locked_dependencies import locked_registry_pairs

FILES = ("source-head.txt", "pyproject.toml", "uv.lock", "dependency-audit.json")
MANIFEST = "runtime-validation.json"
FLOOR = ">=3.13,<3.14"


def candidate_identity(candidate: Path, head: str) -> dict:
    contents = {name: (candidate / name).read_bytes() for name in FILES}
    if contents["source-head.txt"].decode().strip() != head:
        raise ValueError("Candidate source HEAD does not match checkout")
    project = tomllib.loads(contents["pyproject.toml"].decode())
    lock = tomllib.loads(contents["uv.lock"].decode())
    if (project["project"]["requires-python"].replace(" ", "") != FLOOR
            or lock["requires-python"].replace(" ", "") not in {FLOOR, "==3.13.*"}):
        raise ValueError("Not the authorized Python 3.13-only candidate")
    audit = json.loads(contents["dependency-audit.json"])
    count = len(locked_registry_pairs(lock))
    if (audit.get("status") != "pass" or audit.get("findings") != []
            or type(audit.get("package_versions_checked")) is not int
            or audit["package_versions_checked"] != count):
        raise ValueError("Candidate has no complete passing dependency audit")
    return {"source_head": head, "package_versions_checked": count,
            "sha256": {name: hashlib.sha256(data).hexdigest()
                       for name, data in contents.items()}}


def seal_candidate(candidate: Path, head: str) -> dict:
    identity = candidate_identity(candidate, head)
    (candidate / MANIFEST).write_text(json.dumps(identity, sort_keys=True) + "\n", encoding="utf-8")
    return identity


def apply_candidate(candidate: Path, checkout: Path, head: str) -> dict:
    identity = candidate_identity(candidate, head)
    if json.loads((candidate / MANIFEST).read_text(encoding="utf-8")) != identity:
        raise ValueError("Candidate contents differ from sealed audit artifact")
    # Only an isolated CI checkout is changed, never the repository ref.
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(candidate / name, checkout / name)
    return identity


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seal", "apply"))
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    identity = (seal_candidate(args.candidate, head) if args.mode == "seal"
                else apply_candidate(args.candidate, Path.cwd(), head))
    print(json.dumps(identity, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
