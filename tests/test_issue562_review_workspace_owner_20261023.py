"""#562 review Tk owner migration and binding compatibility."""
from __future__ import annotations

import ast
import inspect
from pathlib import Path
from types import SimpleNamespace

from picture_capture import app as app_module
from picture_capture.ui import review_workspace_workflow as leaf

PACKAGE = Path(__file__).resolve().parents[1] / "src/picture_capture"


def test_review_owner_holds_full_functions_and_no_heavy_app_import():
    tree = ast.parse((PACKAGE / "ui/review_workspace_workflow.py").read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    for name in ("_build", "_request_render_rows", "render_rows"):
        assert len(functions[name].body) > 10
    assert not any(
        isinstance(n, ast.ImportFrom) and n.module in {"app", "processing"}
        for n in ast.walk(tree)
    )


def test_review_render_font_setup_does_not_repeat_per_row():
    """Resolve fonts once per page; no unused native measurement."""
    render = ast.parse(inspect.getsource(leaf.render_rows)).body[0]
    calls = [node for node in ast.walk(render) if isinstance(node, ast.Call)]
    def named(nodes, name):
        return [node for node in nodes if isinstance(node.func, ast.Name)
                and node.func.id == name]

    assert len(named(calls, "resolve_content_font_family")) == 2
    assert len(named(calls, "fixed_overlay_control_font")) == 1
    assert len(named(calls, "_entry_font_spec")) == 2
    assert not any(isinstance(node.func, ast.Attribute)
                   and node.func.attr in {"Font", "measure"} for node in calls)
    for loop in ast.walk(render):
        if isinstance(loop, (ast.For, ast.While)):
            loop_calls = [node for node in ast.walk(loop) if isinstance(node, ast.Call)]
            for name in ("resolve_content_font_family", "fixed_overlay_control_font",
                         "_entry_font_spec"):
                assert not named(loop_calls, name)
    row_loop = next(node for node in render.body if isinstance(node, ast.For)
                    and isinstance(node.iter, ast.Call)
                    and isinstance(node.iter.func, ast.Name)
                    and node.iter.func.id == "enumerate")
    editors = [node for node in ast.walk(row_loop) if isinstance(node, ast.Call)
               and isinstance(node.func, ast.Attribute) and node.func.attr == "Entry"]
    assert len(editors) == 2
    assert [next(kw.value.id for kw in node.keywords if kw.arg == "font")
            for node in editors] == ["review_font_spec", "simplified_font_spec"]
    assert all(next(kw.value.value for kw in node.keywords if kw.arg == "width") == 1
               for node in editors)


def test_review_original_signatures_remain_compatible():
    cls = app_module.ReviewWindow
    assert list(inspect.signature(cls._build).parameters) == ["self"]
    signature = inspect.signature(cls._request_render_rows)
    assert list(signature.parameters) == ["self", "focus_index", "reset_scroll"]
    assert signature.parameters["focus_index"].default is None
    assert signature.parameters["reset_scroll"].default is False
    signature = inspect.signature(cls.render_rows)
    assert list(signature.parameters) == ["self", "preloaded_crops"]
    assert signature.parameters["preloaded_crops"].default is None


def test_review_callbacks_delegate_and_preserve_arguments(monkeypatch):
    events = []
    monkeypatch.setattr(leaf, "_build", lambda self, deps: events.append(("build", self, deps)))
    monkeypatch.setattr(
        leaf, "_request_render_rows",
        lambda self, deps, *, focus_index=None, reset_scroll=False:
            events.append(("request", self, deps, focus_index, reset_scroll)),
    )
    monkeypatch.setattr(
        leaf, "render_rows", lambda self, deps, preloaded_crops=None:
        events.append(("render", self, deps, preloaded_crops)),
    )
    owner = SimpleNamespace()
    app_module.ReviewWindow._build(owner)
    app_module.ReviewWindow._request_render_rows(owner, focus_index=2, reset_scroll=True)
    preloaded = []
    app_module.ReviewWindow.render_rows(owner, preloaded)
    assert [x[0] for x in events] == ["build", "request", "render"]
    assert all(x[1] is owner and isinstance(x[2], leaf.ReviewWorkspaceDeps) for x in events)
    assert events[1][3:] == (2, True)
    assert events[2][3] is preloaded


def test_review_deps_capture_live_module_patchpoints(monkeypatch):
    patched = object()
    monkeypatch.setattr(app_module, "review_auto_fit_zoom", patched)
    assert app_module._review_workspace_deps().review_auto_fit_zoom is patched
    assert len(leaf.ReviewWorkspaceDeps.__dataclass_fields__) == 20
    font_token = object()
    monkeypatch.setattr(app_module, "AUTO_FONT_FAMILY", font_token)
    assert app_module._review_workspace_deps().AUTO_FONT_FAMILY is font_token


def test_gray_seed_capability_is_disabled_for_injected_crop_helpers(monkeypatch):
    assert app_module._review_workspace_deps().compact_seed_allowed
    for name in ("_review_crop_context", "_review_line_box", "_review_crop_settings",
                 "derive_geometry", "line_box", "effective_page_settings",
                 "page_template_analysis_image", "replace"):
        with monkeypatch.context() as patch:
            patch.setattr(app_module, name, object())
            assert not app_module._review_workspace_deps().compact_seed_allowed
