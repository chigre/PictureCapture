"""Startup must not resize maximized -> compact before restoring a session."""
from pathlib import Path

import picture_capture.app as module


def test_saved_nonmaximized_presets_do_not_get_an_unnecessary_maximize():
    source = Path(module.__file__).read_text(encoding="utf-8")
    init = (Path(module.__file__).parent / "ui/main_app_initialization.py").read_text(encoding="utf-8")
    assert "_main_app_initialization.initialize_main_app(" in source
    assert 'if self.workspace_mode == "最大":' in init
    assert 'self.after_idle(self._maximize_main_window)' in init
    assert init.index('if self.workspace_mode == "最大":') < init.index(
        'self.after_idle(self._maximize_main_window)'
    )
    assert init.index('self.after_idle(self._maximize_main_window)') < init.index(
        'self.after_idle(self.restore_last_session)'
    )
    # Fit presets must not begin project loading from the nested idle drain
    # inside the sidebar geometry callback; the next timer turn sees its sash.
    assert init.index('self.after_idle(self._ensure_sidebar_navigation_width)') < init.index(
        'self.after_idle(lambda: self.after(0, restore_after_geometry))'
    )
    assert 'if self.workspace_mode in {"最大", "紧凑", "极简"}:' in init
    assert 'if self.project is None and not self._ui_worker_key_active("project-load"):' in init


def test_bat_launch_is_a_pure_direct_runtime_path():
    root = Path(module.__file__).resolve().parents[2]
    bat = (root / "run_windows.bat").read_text(encoding="utf-8")
    assert '".venv\\Scripts\\python.exe" "run.py"' in bat
    assert 'if not exist ".venv\\Scripts\\python.exe"' in bat
    for forbidden in ("uv sync", "uv run", "pip install", "curl", "powershell"):
        assert forbidden not in bat.lower()


def test_initial_preset_fit_uses_observed_canvas_and_falls_back_when_unavailable(monkeypatch):
    from types import SimpleNamespace
    from picture_capture.ui import project_session_workflow as workflow
    from picture_capture.ui import workspace_tools

    app = SimpleNamespace(
        project=None, _restore_workspace_mode_pending=True, workspace_mode="最大",
        canvas=SimpleNamespace(winfo_width=lambda: 986, winfo_height=lambda: 826),
        winfo_height=lambda: 900,
    )
    monkeypatch.setattr(workspace_tools, "_preset_work_geometry", lambda _: (24, 33, 1392, 934))
    assert workflow._startup_preset_fit(app) == ("width", 986)
    app.workspace_mode = "正常"
    assert workflow._startup_preset_fit(app) is None
    for mode in ("紧凑", "极简"):
        app.workspace_mode = mode
        assert workflow._startup_preset_fit(app) == ("height", 860)
    app.canvas.winfo_height = lambda: 1
    assert workflow._startup_preset_fit(app) is None
    app.workspace_mode = "最大"
    app.canvas.winfo_width = lambda: 1
    assert workflow._startup_preset_fit(app) is None
    app.canvas.winfo_width = lambda: 986
    app._restore_workspace_mode_pending = False
    assert workflow._startup_preset_fit(app) is None
    app._restore_workspace_mode_pending = True
    app.project = object()
    assert workflow._startup_preset_fit(app) is None


def test_x11_unacknowledged_maximize_prepares_final_fallback_geometry(monkeypatch):
    """An EWMH request can succeed without any window manager resizing Tk."""
    import tkinter as tk
    from types import SimpleNamespace
    from picture_capture.ui import main_appearance_policy, workspace_tools

    calls = []
    def unsupported_state(_mode):
        calls.append(("state", _mode))
        raise tk.TclError("bad state")

    app = SimpleNamespace(
        state=unsupported_state,
        tk=SimpleNamespace(call=lambda *args: "x11"),
        geometry=lambda spec: calls.append(("geometry", spec)),
        attributes=lambda *args: calls.append(("attributes", *args)),
    )
    monkeypatch.setattr(workspace_tools, "_preset_work_geometry", lambda _: (24, 33, 1392, 934))
    main_appearance_policy._maximize_main_window(
        app, deps={"tk": tk, "_screen_work_area": lambda _: (24, 33, 1392, 960)},
    )
    assert calls == [("state", "zoomed"), ("geometry", "1392x934+24+33"),
                     ("attributes", "-zoomed", True)]


def test_native_maximize_does_not_request_fallback(monkeypatch):
    from types import SimpleNamespace
    import tkinter as tk
    from picture_capture.ui import main_appearance_policy, workspace_tools
    calls = []
    app = SimpleNamespace(state=lambda mode: calls.append(("state", mode)))
    monkeypatch.setattr(workspace_tools, "_preset_work_geometry",
                        lambda _: (_ for _ in ()).throw(AssertionError("unexpected fallback")))
    main_appearance_policy._maximize_main_window(app, deps={"tk": tk, "_screen_work_area": None})
    assert calls == [("state", "zoomed")]


def test_non_x11_native_attribute_fallback_contract_is_unchanged(monkeypatch):
    import tkinter as tk
    from types import SimpleNamespace
    from picture_capture.ui import main_appearance_policy, workspace_tools

    monkeypatch.setattr(workspace_tools, "_preset_work_geometry",
                        lambda _: (_ for _ in ()).throw(AssertionError("not X11")))
    calls = []
    def unsupported(_mode):
        raise tk.TclError("state unsupported")
    def request(*args):
        calls.append(("attributes", *args))
        raise tk.TclError("attribute unsupported")

    app = SimpleNamespace(state=unsupported, attributes=request,
                          tk=SimpleNamespace(call=lambda *args: "aqua"),
                          geometry=lambda spec: calls.append(("geometry", spec)))
    main_appearance_policy._maximize_main_window(
        app, deps={"tk": tk, "_screen_work_area": lambda _: (10, 20, 1280, 720)},
    )
    assert calls == [("attributes", "-zoomed", True), ("geometry", "1280x720+10+20")]
