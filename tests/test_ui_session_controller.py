from __future__ import annotations

import ast
import json
import pytest
from pathlib import Path
from types import SimpleNamespace

from picture_capture.ui.controllers import session as session_controller


ROOT = Path(__file__).resolve().parents[1]


class _Var:
    def __init__(self, value="") -> None:
        self.value = value

    def get(self):
        return self.value

    def set(self, value) -> None:
        self.value = value


def test_session_controller_has_no_reverse_app_dependency() -> None:
    source = Path(session_controller.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "picture_capture.app" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "picture_capture.app"}


def test_session_controller_persists_current_session_state(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "session_state.json"
    app = SimpleNamespace(
        _session_path=path,
        _last_session={},
        project=SimpleNamespace(root=tmp_path / "project"),
        current_page=tmp_path / "project" / "page001.png",
        current_index=7,
        settings=SimpleNamespace(image_suffix=".png"),
        page_range_var=_Var("specified"),
        page_range_spec_var=_Var("10-20"),
        view_scale=1.25,
        appearance_preference="dark",
        section_expanded={"pages": True, "normal": False},
    )

    controller = session_controller.SessionController(app)
    controller.save_state()

    assert path.exists()
    saved = controller.read_state()
    assert saved["last_project"] == str(tmp_path / "project")
    assert saved["last_page"] == "page001.png"
    assert saved["last_page_index"] == 7
    assert saved["page_range"] == "specified"
    assert saved["page_range_spec"] == "10-20"
    assert saved["view_zoom_percent"] == 125
    assert saved["appearance_mode"] == "dark"
    assert saved["section_expanded"] == {"pages": True, "normal": False}

    # Count the actual atomic publications, not just a changed timestamp.
    original_replace = Path.replace
    publications = []

    def replace(source, target):
        publications.append(target)
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", replace)
    controller.save_state()
    assert publications == []
    app.current_index = 8
    controller.save_state()
    assert publications == [path]
    assert controller.read_state()["last_page_index"] == 8

    # Equal in-memory state is insufficient when the current file is gone,
    # externally changed or invalid UTF-8.
    path.unlink()
    controller.save_state()
    assert publications == [path, path]
    path.write_text("{}", encoding="utf-8")
    controller.save_state()
    assert publications == [path, path, path]
    path.write_bytes(b"\xff")
    controller.save_state()
    assert publications == [path, path, path, path]
    assert controller.read_state() == app._last_session

    # Do not treat a failed atomic replacement as a successful save.
    def fail_replace(source, target):
        raise OSError("injected session write failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    app.current_index = 9
    controller.save_state()
    assert controller.read_state()["last_page_index"] == 8
    assert app._last_session["last_page_index"] == 8
    assert set(tmp_path.iterdir()) == {path}
    monkeypatch.setattr(Path, "replace", replace)
    controller.save_state()
    assert publications == [path, path, path, path, path]
    assert controller.read_state()["last_page_index"] == 9


def test_session_restore_delegates_project_loading_with_saved_targets(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    calls = []
    status = _Var()
    page_range = _Var("current")
    page_range_spec = _Var("")

    def load_project(project_root, **kwargs) -> None:
        calls.append((project_root, kwargs))

    app = SimpleNamespace(
        _last_session={
            "last_project": str(root),
            "last_page": "page010.png",
            "last_page_index": 9,
            "image_suffix": ".png",
            "page_range": "specified",
            "page_range_spec": "10-25",
            "view_zoom_percent": 140,
        },
        status_var=status,
        page_range_var=page_range,
        page_range_spec_var=page_range_spec,
        _load_project=load_project,
    )

    session_controller.SessionController(app).restore_last_session()

    assert page_range.value == "specified"
    assert page_range_spec.value == "10-25"
    assert calls == [
        (
            root,
            {
                "requested_suffix": ".png",
                "target_page": "page010.png",
                "target_index": 9,
                "target_view_scale": 1.4,
            },
        )
    ]
    assert status.value == f"正在后台恢复上次项目：{root}"


def test_app_keeps_session_compatibility_wrappers() -> None:
    app = (ROOT / "src" / "picture_capture" / "app.py").read_text(encoding="utf-8")
    start = app.index("class PictureCaptureApp")
    body = app[start:]

    assert "def _default_session_state_path(" in body
    assert "def _read_session_state(" in body
    assert "def _save_session_state(" in body
    assert "def restore_last_session(" in body


def _session_app(path, index):
    return SimpleNamespace(
        _session_path=path, _last_session={}, project=None,
        current_page=None, current_index=index,
        settings=SimpleNamespace(image_suffix=".png"),
        view_scale=1.0, appearance_preference="dark", section_expanded={},
    )


def test_interleaved_session_publications_own_separate_stages(tmp_path, monkeypatch):
    path = tmp_path / "session_state.json"
    a, b = _session_app(path, 1), _session_app(path, 2)
    original_replace = Path.replace
    stages = []

    def replace(source, target):
        stages.append(source)
        if len(stages) == 1:
            session_controller.SessionController(b).save_state()
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", replace)
    session_controller.SessionController(a).save_state()
    assert len(set(stages)) == 2
    assert json.loads(path.read_text(encoding="utf-8"))["last_page_index"] == 1
    assert a._last_session["last_page_index"] == 1
    assert b._last_session["last_page_index"] == 2
    assert set(tmp_path.iterdir()) == {path}


@pytest.mark.parametrize("kind", ["regular", "directory"])
def test_session_ignores_unowned_legacy_stage(tmp_path, kind):
    path = tmp_path / "session_state.json"
    legacy = path.with_suffix(".tmp")
    if kind == "regular":
        legacy.write_text("keep", encoding="utf-8")
    else:
        legacy.mkdir()
    session_controller.SessionController(_session_app(path, 1)).save_state()
    assert json.loads(path.read_text(encoding="utf-8"))["last_page_index"] == 1
    if kind == "regular":
        assert legacy.read_text(encoding="utf-8") == "keep"
    else:
        assert legacy.is_dir()
    assert set(tmp_path.iterdir()) == {path, legacy}


@pytest.mark.parametrize("blocked", ["project", "committing", "closing", "shutdown", "loading"])
@pytest.mark.parametrize("has_saved_project", [True, False])
def test_retired_startup_restore_preserves_new_navigation_and_ranges(tmp_path, blocked, has_saved_project):
    calls = []
    app = SimpleNamespace(
        project=None, _last_session={"last_project": str(tmp_path) if has_saved_project else "",
                                     "page_range": "specified", "page_range_spec": "10-25"},
        page_range_var=_Var("current"), page_range_spec_var=_Var("2"),
        status_var=_Var("user navigation"),
        _load_project=lambda *a, **kw: calls.append("load"),
        _restore_workspace_layout=lambda: calls.append("layout"),
        _ui_worker_key_active=lambda key: blocked == "loading" and key == "project-load",
    )
    if blocked == "project":
        app.project = SimpleNamespace(root=tmp_path / "new")
    elif blocked == "committing":
        app._project_switch_committing = True
    elif blocked == "closing":
        app._ui_close_requested = True
    elif blocked == "shutdown":
        app._ui_worker_shutdown = True
    session_controller.SessionController(app).restore_last_session()
    assert calls == []
    assert app.page_range_var.get() == "current"
    assert app.page_range_spec_var.get() == "2"
    assert app.status_var.get() == "user navigation"


def test_startup_without_saved_project_still_restores_layout():
    calls = []
    app = SimpleNamespace(project=None, _last_session={},
                          _restore_workspace_layout=lambda: calls.append("layout"),
                          _ui_worker_key_active=lambda _: False)
    session_controller.SessionController(app).restore_last_session()
    assert calls == ["layout"]


def test_startup_current_session_skips_legacy_discovery_and_exists_probe(tmp_path, monkeypatch):
    path = tmp_path / "session_state.json"
    path.write_text('{"last_page_index": 8}', encoding="utf-8")
    def unexpected(*args, **kwargs):
        pytest.fail("valid current session should need only its direct read")
    monkeypatch.setattr(session_controller, "legacy_user_config_files", unexpected)
    monkeypatch.setattr(Path, "exists", unexpected)
    controller = session_controller.SessionController(SimpleNamespace(_session_path=path))
    assert controller.read_state() == {"last_page_index": 8}


@pytest.mark.parametrize("primary", [None, "{bad", "[]", "{}", "invalid UTF-8"])
def test_startup_session_preserves_legacy_precedence_and_empty_dict(tmp_path, monkeypatch, primary):
    path = tmp_path / "session_state.json"
    legacy = tmp_path / "legacy.json"
    legacy.write_text('{"last_page_index": 12}', encoding="utf-8")
    if primary == "invalid UTF-8":
        path.write_bytes(b"\xff")
    elif primary is not None:
        path.write_text(primary, encoding="utf-8")
    calls = []
    def discover(filename):
        calls.append(filename)
        return (legacy,)
    monkeypatch.setattr(session_controller, "legacy_user_config_files", discover)
    controller = session_controller.SessionController(SimpleNamespace(_session_path=path))
    assert controller.read_state() == ({} if primary == "{}" else {"last_page_index": 12})
    assert calls == ([] if primary == "{}" else [session_controller.SESSION_STATE_FILENAME])
