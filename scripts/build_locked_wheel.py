"""Build the project wheel with a hash-bound isolated setuptools backend."""
from __future__ import annotations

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


def main() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    constraint = build_constraint(project, lock)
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
