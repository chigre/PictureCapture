from __future__ import annotations

"""Run application tests inside the explicit non-GUI composition profile.

The package itself is intentionally import-inert.  Most tests exercise the
composed application/service behavior rather than bare library imports, so the
shared core is prepared before pytest imports individual test modules.  Tests of
package-import cleanliness use fresh subprocesses and therefore remain isolated
from this harness composition.
"""

import pytest

from picture_capture.bootstrap.core import build_core_services


build_core_services()


@pytest.fixture(scope="session")
def review_window_adapter_ast():
    """Read-only wrapper lookup for the static ReviewWindow owner tests."""
    import ast
    from pathlib import Path
    from types import MappingProxyType

    source = Path(__file__).resolve().parents[1] / "src" / "picture_capture" / "app.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                 and node.name == "ReviewWindow")
    return MappingProxyType({
        node.name: node for node in owner.body if isinstance(node, ast.FunctionDef)
    })


@pytest.fixture(scope="session")
def main_app_adapter_ast():
    """Shared read-only method lookup for static main-window owner checks."""
    import ast
    from pathlib import Path
    from types import MappingProxyType

    source = Path(__file__).resolve().parents[1] / "src" / "picture_capture" / "app.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                 and node.name == "PictureCaptureApp")
    return MappingProxyType({
        node.name: node for node in owner.body if isinstance(node, ast.FunctionDef)
    })
