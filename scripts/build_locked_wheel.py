"""Build the project wheel with a hash-bound isolated setuptools backend."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def build_constraint(project: dict, lock: dict) -> str:
    build = project["build-system"]
    requirements = build["requires"]
    if (build["build-backend"] != "setuptools.build_meta"
            or len(requirements) != 1
            or not re.fullmatch(r"setuptools>=\d+(?:\.\d+)*", requirements[0])
            or build.get("backend-path")):
        raise ValueError("Unexpected build backend contract; review build dependencies")
    rows = [row for row in lock["package"] if row["name"] == "setuptools"]
    if len(rows) != 1:
        raise ValueError("Expected exactly one locked setuptools version")
    row = rows[0]
    version = row["version"]
    if (row["source"] != {"registry": "https://pypi.org/simple"}
            or not re.fullmatch(r"\d+(?:\.\d+)*", version)):
        raise ValueError("Unexpected setuptools registry or version")
    filename = f"setuptools-{version}-py3-none-any.whl"
    wheels = []
    for wheel in row.get("wheels", []):
        url = urlsplit(wheel["url"])
        if (url.scheme == "https" and url.netloc == "files.pythonhosted.org"
                and url.path.rsplit("/", 1)[-1] == filename):
            wheels.append(wheel)
    if len(wheels) != 1:
        raise ValueError("Expected exactly one official universal setuptools wheel")
    digest = wheels[0]["hash"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Invalid setuptools wheel SHA-256")
    return f"setuptools=={version} --hash={digest}\n"


def write_github_constraint(constraint: str, runner_temp: Path, github_env: Path) -> Path:
    """Keep a fresh constraint file available to subsequent steps in one job."""
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", prefix="pc-build-constraints-",
        suffix=".txt", dir=runner_temp.resolve(), delete=False,
    ) as handle:
        path = Path(handle.name)
        handle.write(constraint)
    if "\n" in str(path) or "\r" in str(path):
        path.unlink()
        raise ValueError("Invalid runner constraint path")
    with github_env.open("a", encoding="utf-8") as handle:
        handle.write(f"UV_BUILD_CONSTRAINT={path}\n")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github-env", action="store_true", help="Export the locked build constraint for later CI steps")
    args = parser.parse_args()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    constraint = build_constraint(project, lock)
    if args.github_env:
        write_github_constraint(constraint, Path(os.environ["RUNNER_TEMP"]), Path(os.environ["GITHUB_ENV"]))
        return
    with tempfile.TemporaryDirectory(prefix="pc-build-constraints-") as temp:
        path = Path(temp) / "build-constraints.txt"
        path.write_text(constraint, encoding="utf-8")
        subprocess.run(
            ["uv", "build", "--wheel", "--build-constraint", str(path),
             "--require-hashes", "--no-cache"],
            cwd=ROOT, check=True,
        )


if __name__ == "__main__":
    main()
