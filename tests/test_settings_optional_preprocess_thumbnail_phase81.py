"""Optional writers preserve runtime semantics and honor uncertain disk state."""
from pathlib import Path
from types import SimpleNamespace as NS
import json

import pytest

from picture_capture.ui import page_thumbnails as thumbnails, preprocess_workflow as preprocess
from picture_capture.ui.settings.publication_guard import (
    mark_project_publication_uncertain, project_publication_warning,
)


class Settings:
    def __init__(self):
        self.page_list_thumbnail_size = 80
        self.preprocess_safety_margin_px = 20
        self.preprocess_auto_deskew = True
        self.preprocess_geometry_mode = "auto"

    def to_json(self, path):
        Path(path).write_text(json.dumps(vars(self)), encoding="utf-8")


def make_app(tmp_path):
    settings = Settings()
    project = NS(root=tmp_path, settings=settings)
    notices = []
    app = NS(settings=settings, project=project, status_var=NS(set=notices.append))
    return app, project, tmp_path / "settings.json", notices


@pytest.mark.parametrize("failure", ["none", "stage", "replace", "after_replace", "fenced", "switch"])
def test_thumbnail_settings_publish_before_adoption(tmp_path, monkeypatch, failure):
    app, project, target, notices = make_app(tmp_path)
    target.write_text("old", encoding="utf-8")
    monkeypatch.setattr(thumbnails, "settings_path", lambda root: target)
    original = Settings.to_json
    replace = thumbnails.os.replace
    calls = []
    def write(proposed, path):
        assert proposed is not app.settings
        assert app.settings.page_list_thumbnail_size == 80
        calls.append("stage")
        if failure == "stage":
            raise OSError("stage")
        original(proposed, path)
        if failure == "switch":
            app.project = NS(root=tmp_path / "other")
    def publish(source, dest):
        calls.append("replace")
        assert app.settings.page_list_thumbnail_size == 80
        if failure == "replace":
            raise OSError("replace")
        replace(source, dest)
        if failure == "after_replace":
            raise OSError("after replace")
    monkeypatch.setattr(Settings, "to_json", write)
    monkeypatch.setattr(thumbnails.os, "replace", publish)
    if failure == "fenced":
        mark_project_publication_uncertain(app, project, "previous uncertain")
    ctrl = NS(app=app)
    assert thumbnails.PageThumbnailController._save(ctrl, "page_list_thumbnail_size", 120) is (failure == "none")
    assert app.settings.page_list_thumbnail_size == (120 if failure == "none" else 80)
    assert bool(project_publication_warning(app)) is (failure in {"replace", "after_replace", "fenced"})
    if failure in {"none", "after_replace"}:
        assert json.loads(target.read_text(encoding="utf-8"))["page_list_thumbnail_size"] == 120
    else:
        assert target.read_text(encoding="utf-8") == "old"
    assert not list(tmp_path.glob(".thumbnail-settings-*"))
    assert calls == ([] if failure == "fenced" else ["stage"] if failure in {"stage", "switch"} else ["stage", "replace"])


@pytest.mark.parametrize("mode", ["geometry", "export"])
@pytest.mark.parametrize("failure", ["none", "write", "fenced"])
def test_preprocess_settings_preserve_session_and_report_uncertainty(tmp_path, monkeypatch, mode, failure):
    app, project, target, notices = make_app(tmp_path)
    calls, analyses = [], []
    app._preprocess_mode_active = lambda: True
    app.current_index = 0
    app.current_page = tmp_path / "page.png"
    app._preprocess_config = lambda: (30, False, "perspective")
    app.preprocess_safety_var = NS(set=lambda v: None)
    app.preprocess_status_var = NS(set=lambda v: None)
    app.analyze_preprocess_current = lambda **kw: analyses.append("analysis")
    app._preprocess_export_config = lambda: (True, "custom", 100, 200, 1, 2, 3, 4, "left", "top")
    for name in ("canvas_width", "canvas_height", "margin_top", "margin_bottom", "margin_left", "margin_right"):
        setattr(app, "preprocess_export_" + name + "_var", NS(set=lambda v: None))
    app._set_current_preprocess_status = lambda result: analyses.append("refresh")
    app._preprocess_result_for_page = lambda index: None
    original = Settings.to_json
    def write(settings, path):
        calls.append(path)
        if failure == "write":
            raise OSError("injected")
        original(settings, path)
    monkeypatch.setattr(Settings, "to_json", write)
    if failure == "fenced":
        mark_project_publication_uncertain(app, project, "previous uncertain")
    callback = preprocess._preprocess_settings_changed if mode == "geometry" else preprocess._preprocess_export_settings_changed
    deps = NS(settings_path=lambda root: target)
    callback(app, deps)
    callback(app, deps)
    assert len(calls) == (0 if failure == "fenced" else 1)
    assert analyses == (["analysis"] if mode == "geometry" else ["refresh"])
    assert bool(project_publication_warning(app)) is (failure != "none")
    assert target.exists() is (failure == "none")
    assert bool(notices) is (failure != "none")
    if mode == "geometry":
        assert app.settings.preprocess_safety_margin_px == 30
    else:
        assert app.settings.preprocess_export_canvas_width == 100
