"""Release jobs must not interpolate a dispatch tag into executable shell."""
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("filename,variable", [
    ("release.yml", "RELEASE_TAG"), ("build-macos.yml", "TAG"),
])
def test_release_checkout_and_publish_are_tag_bound_and_separate(filename, variable):
    source = (ROOT / ".github/workflows" / filename).read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in source
    assert "persist-credentials: false" in source
    assert f"ref: refs/tags/${{{{ env.{variable} }}}}" in source
    assert source.index("Validate release tag before checkout") < source.index("actions/checkout@")
    assert "    needs: build" in source
    assert "    permissions:\n      contents: write" in source
    assert source.index("actions/upload-artifact@") < source.index("actions/download-artifact@")
    assert "--verify-tag" in source
    assert "--clobber" not in source
    # Dispatch values may be passed as environment/input data, not embedded
    # in a run block. In particular, a quoted expression is still interpolation.
    assert not re.search(r"run:.*\$\{\{\s*(?:env\.(?:TAG|RELEASE_TAG)|inputs\.)", source)
    assert not re.search(r"^\s+(?:zip|gh) .*\$\{\{", source, re.M)


def test_macos_packaging_uses_audited_lock_group():
    import tomllib

    source = (ROOT / ".github/workflows/build-macos.yml").read_text(encoding="utf-8")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    assert "uv sync --locked --no-dev --group macos-build" in source
    assert "uv pip install pyinstaller" not in source
    assert "uv run --no-sync pyinstaller" in source
    assert any(req.startswith("pyinstaller") for req in project["dependency-groups"]["macos-build"])
    assert any(row["name"] == "pyinstaller" for row in lock["package"])
