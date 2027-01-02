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


@pytest.fixture
def create_native_tk():
    """Allow headless Linux GUI skips, but do not hide Tcl/Tk runtime failures."""
    import sys
    import tkinter as tk

    def create():
        try:
            return tk.Tk()
        except tk.TclError as exc:
            message = str(exc).lower()
            if sys.platform == "linux" and (
                "no display name and no $display environment variable" in message
                or "couldn't connect to display" in message
            ):
                pytest.skip(f"Tk display unavailable: {exc}")
            raise

    return create


_WINDOWS_TCL_DIAGNOSTICS = pytest.StashKey[bool]()


def _windows_tcl_init_diagnostics():
    """Distinguish a runner-wide Tcl bootstrap failure from pytest process state."""
    import ctypes
    import os
    from pathlib import Path
    import subprocess
    import sys
    import threading
    from tkinter import TclVersion

    details = [
        f"Python {sys.version}; executable={sys.executable!r}; base={sys.base_prefix!r}",
        f"cwd={os.getcwd()!r}; thread={threading.current_thread().name!r}",
        f"TCL_LIBRARY={os.environ.get('TCL_LIBRARY')!r}; TK_LIBRARY={os.environ.get('TK_LIBRARY')!r}",
    ]
    try:
        from ctypes import wintypes

        get_count = ctypes.WinDLL("kernel32", use_last_error=True).GetProcessHandleCount
        get_count.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        get_count.restype = wintypes.BOOL
        count = wintypes.DWORD()
        if not get_count(wintypes.HANDLE(-1), ctypes.byref(count)):
            raise ctypes.WinError(ctypes.get_last_error())
        details.append(f"Same-process Windows handle count: {count.value}")
    except (OSError, AttributeError) as exc:
        details.append(f"Handle count unavailable: {exc!r}")

    script_root = Path(sys.base_prefix) / "tcl" / f"tcl{TclVersion}"
    configured = os.environ.get("TCL_LIBRARY")
    candidates = dict.fromkeys(
        [script_root / "init.tcl", Path(configured) / "init.tcl"] if configured
        else [script_root / "init.tcl"]
    )
    for script in candidates:
        try:
            details.append(f"Same-process Python read {script}: {len(script.read_bytes())} bytes")
        except OSError as exc:
            details.append(f"Same-process Python read {script} failed: {exc!r}")

    try:
        child = subprocess.run(
            [sys.executable, "-c",
             "import tkinter; t = tkinter.Tcl(); print(t.eval('info patchlevel')); "
             "print(t.eval('info library'))"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=8, check=False,
        )
        details.append(f"Fresh-process Tcl probe exit={child.returncode}:\n"
                       f"{child.stdout.strip()}\n{child.stderr.strip()}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        details.append(f"Fresh-process Tcl probe unavailable: {exc!r}")
    return "\n".join(details)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """Log one matching Windows failure per run; do not catch, skip or retry it."""
    report = yield
    from sys import platform

    if platform != "win32" or not report.failed or call.excinfo is None:
        return report
    from tkinter import TclError

    error = call.excinfo.value
    if not isinstance(error, TclError) or not any(
        marker in str(error)
        for marker in ("find a usable init.tcl", 'invalid command name "tcl_findLibrary"')
    ):
        return report
    if item.config.stash.get(_WINDOWS_TCL_DIAGNOSTICS, False):
        return report
    item.config.stash[_WINDOWS_TCL_DIAGNOSTICS] = True
    try:
        diagnostics = _windows_tcl_init_diagnostics()
    except Exception as exc:  # A diagnostic must never mask the original failure.
        diagnostics = f"Could not collect Tcl diagnostic: {exc!r}"
    report.sections.append(("Windows Tcl initialization diagnostic", diagnostics))
    return report
