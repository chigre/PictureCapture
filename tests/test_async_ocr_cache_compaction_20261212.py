"""OCR compaction dispatch is off the UI thread with a frozen page scope."""
from types import SimpleNamespace
from pathlib import Path
import json

from picture_capture.ui.page_scope_workflow import cleanup_paddleocr_temp_selected_scope


def scene(tmp_path):
    root = tmp_path / "cache"
    root.mkdir()
    for stem in ("a", "b"):
        (root / f"{stem}.json").write_text("{}", encoding="utf-8")
    state = SimpleNamespace(project=SimpleNamespace(root=tmp_path, images=[Path("a.png"), Path("b.png")]),
                            _batch_active=False, selected_page_indices=lambda: [0])
    status = []
    state.status_var = SimpleNamespace(set=status.append)
    calls = []
    state._start_batch_task = lambda *args, **kwargs: calls.append((args, kwargs))
    messages = SimpleNamespace(askyesno=lambda *args, **kwargs: True, showinfo=lambda *args, **kwargs: None,
                               showwarning=lambda *args, **kwargs: None)
    touched = []
    def compact(path):
        touched.append(path)
        return (10, 5, 0)
    deps = SimpleNamespace(messagebox=messages, ocr_cache_root=lambda _: root,
                           compact_ocr_cache_file=compact, json=json)
    return state, deps, calls, touched, root, status


def test_compaction_defers_writes_until_batch_worker(tmp_path):
    app, deps, calls, touched, root, status = scene(tmp_path)
    cleanup_paddleocr_temp_selected_scope(app, deps)
    assert not touched
    args, kwargs = calls[0]
    assert args[1] == ("a",)
    assert kwargs["allow_page_navigation"] is False
    assert kwargs["allow_pdic_edits"] is False
    worker, done = args[2:4]
    result = worker("a", 1, 1)
    assert touched == [root / "a.json"]
    done(1, 1, False, [result], None)
    assert "已优化 1 页" in status[-1]


def test_compaction_refuses_project_change_during_confirmation(tmp_path):
    app, deps, calls, touched, root, status = scene(tmp_path)
    def confirm(*args, **kwargs):
        app.project = SimpleNamespace(root=tmp_path / "other", images=[Path("a.png")])
        return True
    deps.messagebox.askyesno = confirm
    cleanup_paddleocr_temp_selected_scope(app, deps)
    assert not calls and not touched


def test_compaction_busy_batch_refuses_before_prompt(tmp_path):
    app, deps, calls, touched, root, status = scene(tmp_path)
    app._batch_active = True
    def forbidden(*args, **kwargs):
        raise AssertionError("must not prompt during another batch")
    deps.messagebox.askyesno = forbidden
    cleanup_paddleocr_temp_selected_scope(app, deps)
    assert not calls and not touched
