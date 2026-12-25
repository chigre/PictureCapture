"""Optional GUI settings writes must not undo committed text or live bookmarks."""
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui.settings.publication_guard import (
    mark_project_publication_uncertain, project_publication_warning, publish_page_bookmarks,
)
from picture_capture.ui import page_index_workflow as page_index


def fixture(tmp_path, *, separate=False):
    class Settings:
        def __init__(self):
            self.page_bookmarks = ["old"]
        def to_json(self, path):
            path.write_text(",".join(self.page_bookmarks), encoding="utf-8")
    settings = Settings()
    project = NS(root=tmp_path, settings=Settings() if separate else settings,
                 images=[tmp_path / "new.png"])
    app = NS(project=project, settings=settings)
    return app, project, tmp_path / "settings.json"


@pytest.mark.parametrize("separate", [False, True])
def test_bookmark_adoption_follows_confirmed_publication(tmp_path, separate, monkeypatch):
    app, project, target = fixture(tmp_path, separate=separate)
    original = type(app.settings).to_json
    def write(proposal, path):
        assert proposal is not app.settings and proposal is not project.settings
        assert proposal.page_bookmarks == ["new"]
        assert app.settings.page_bookmarks == project.settings.page_bookmarks == ["old"]
        original(proposal, path)
    monkeypatch.setattr(type(app.settings), "to_json", write)
    publish_page_bookmarks(app, project, ["new"], target)
    assert app.settings.page_bookmarks == project.settings.page_bookmarks == ["new"]
    assert target.read_text(encoding="utf-8") == "new"


@pytest.mark.parametrize("after_write", [False, True])
def test_bookmark_failure_preserves_live_lists_and_fences_repeat(tmp_path, after_write):
    app, project, target = fixture(tmp_path, separate=True)
    target.write_text("original", encoding="utf-8")
    calls = []
    def fail(path):
        calls.append(path)
        if after_write:
            path.write_text("possibly published", encoding="utf-8")
        raise OSError("injected")
    app.settings.to_json = fail
    for _ in range(2):
        with pytest.raises(RuntimeError, match="保存未确认"):
            publish_page_bookmarks(app, project, ["new"], target)
    assert calls == [target]
    assert app.settings.page_bookmarks == project.settings.page_bookmarks == ["old"]
    assert target.read_text(encoding="utf-8") == ("possibly published" if after_write else "original")
    assert project_publication_warning(app)


def test_normal_bookmark_click_fenced_without_redraw(tmp_path):
    app, project, target = fixture(tmp_path)
    messages = []
    app.status_var = NS(set=messages.append)
    app.page_list = NS(identify_region=lambda *a: "cell", identify_column=lambda *a: "#1",
                       identify_row=lambda *a: "0")
    app._preprocess_mode_active = lambda: False
    app._bookmark_stems = lambda: set(app.settings.page_bookmarks)
    app._update_page_row = lambda *_: pytest.fail("unconfirmed bookmark rendered")
    mark_project_publication_uncertain(app, project, "prior write uncertain")
    deps = NS(settings_path=lambda root: target, _natural_text_key=str)
    assert page_index._page_list_bookmark_click(app, deps, NS(x=0, y=0)) == "break"
    assert app.settings.page_bookmarks == ["old"] and not target.exists()
    assert "未确认" in messages[-1]


@pytest.mark.parametrize("already_fenced", [False, True])
def test_review_settings_failure_does_not_replay_committed_text(tmp_path, monkeypatch, already_fenced):
    from picture_capture.ui import review_page_lifecycle as review
    from picture_capture.proofreading import main_editor_sync
    from picture_capture.proofreading.save_notices import SETTINGS_WARNING, review_save_warning_suffix

    app, project, target = fixture(tmp_path)
    app.current_index = 0
    app.current_page = project.images[0]
    messages = ["文字已保存"]
    app.status_var = NS(get=lambda: messages[-1], set=messages.append)
    app._foreground_batch_state = lambda index: None
    app.redraw = lambda: None
    commits = []
    view = NS(parent=app, _bound_row_entries=lambda: [])
    for name, result in (("_refuse_batch_review_write", False), ("_refuse_uncertain_review_save", False),
                         ("_owns_rendered_original_rows", True), ("_owns_rendered_simplified_rows", True)):
        monkeypatch.setattr(review, name, lambda *a, result=result: result)
    monkeypatch.setattr(main_editor_sync, "bridge_main_canvas_text_into_review", lambda v: None)
    monkeypatch.setattr(review, "_commit_current_review", lambda v: commits.append("pdic") or True)
    calls = []
    def fail(path):
        calls.append(path)
        raise OSError("injected")
    app.settings.to_json = fail
    if already_fenced:
        mark_project_publication_uncertain(app, project, "prior write uncertain")
    assert review.save(view, NS(settings_path=lambda root: target)) is True
    assert commits == ["pdic"]
    assert len(calls) == (0 if already_fenced else 1)
    assert SETTINGS_WARNING in messages[-1] and SETTINGS_WARNING in review_save_warning_suffix(app)
    assert project_publication_warning(app)
