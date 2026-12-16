"""Current-page simplified persistence and independent main writer."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from picture_capture.io.formats import pdic_path
from picture_capture.persistence.project_storage import simplified_review_path_for_image
from picture_capture.proofreading import transactions as tx
from picture_capture.proofreading.simplified_review import (
    guarded_write_records, read_records, write_records,
)
from picture_capture.ui import review_simplified_workflow as ui


def scene(tmp_path):
    page = tmp_path / "page.png"
    page.write_bytes(b"fake source image")
    pdic_path(page).parent.mkdir(parents=True, exist_ok=True)
    path = simplified_review_path_for_image(page)
    path.parent.mkdir(parents=True, exist_ok=True)
    initial = {"10,20": {"x": 10, "y": 20, "source_word": "head",
                          "text": "manual original", "manual": True}}
    write_records(path, page.stem, initial)
    app = SimpleNamespace(project=SimpleNamespace(images=[page]), current_page=page)
    review = SimpleNamespace(parent=app, _rendered_page_stem=page.stem,
                             _simplified_page_cache={}, _simplified_dirty_pages={page.stem})
    deps = SimpleNamespace(read_simplified_records=read_records,
                           write_simplified_records=write_records,
                           simplified_review_path_for_image=simplified_review_path_for_image)
    review._simplified_page_records = lambda stem: ui._simplified_page_records(review, deps, stem)
    return page, path, review, deps


def test_cross_page_cached_write_cannot_modify_original_sidecar(tmp_path):
    page, path, review, deps = scene(tmp_path)
    review._simplified_page_records(page.stem)
    old = path.read_bytes()
    review.parent.current_page = tmp_path / "next.png"
    with pytest.raises(RuntimeError, match="页面"):
        ui._persist_simplified_page(review, deps, page.stem)
    assert path.read_bytes() == old


def test_old_focusout_callback_cannot_modify_other_page_cache(tmp_path):
    page, path, review, deps = scene(tmp_path)
    records = review._simplified_page_records(page.stem)
    original = dict(records)
    review.parent.current_page = tmp_path / "next.png"
    review.row_entries = [SimpleNamespace(x=10, y=20, word="head")]
    review.parent.entries = review.row_entries
    review.vars = [SimpleNamespace(get=lambda: "head")]
    review.simplified_vars = [SimpleNamespace(get=lambda: "changed")]
    review.simplified_actual_values = ["manual original"]
    review.simplified_manual_flags = [True]
    ui._capture_simplified_edits(review, deps, page.stem)
    assert records == original


def test_main_window_review_refusal_never_downgrades_to_raw_write(tmp_path):
    from picture_capture.ui import main_entry_actions as main
    page, path, review, deps = scene(tmp_path)
    row = SimpleNamespace(x=10, y=20, word="head")
    records = review._simplified_page_records(page.stem)
    review._simplified_dirty_pages = set()
    review._persist_simplified_page = lambda stem: (_ for _ in ()).throw(RuntimeError("outside writer"))
    app = SimpleNamespace(current_page=page, review_window=review)
    main_deps = SimpleNamespace(
        simplified_entry_key=lambda x, y: f"{x},{y}",
        simplified_review_path_for_image=simplified_review_path_for_image,
        read_simplified_records=read_records,
        write_simplified_records=write_records,
    )
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="outside writer"):
        main._delete_aligned_simplified_entry(app, main_deps, row)
    assert path.read_bytes() == before
    assert "10,20" in records
    assert not review._simplified_dirty_pages


def test_main_window_without_review_uses_same_guarded_writer(tmp_path):
    from picture_capture.ui import main_entry_actions as main
    page, path, review, deps = scene(tmp_path)
    row = SimpleNamespace(x=10, y=20, word="head")
    app = SimpleNamespace(current_page=page, review_window=None)
    main_deps = SimpleNamespace(
        simplified_entry_key=lambda x, y: f"{x},{y}",
        simplified_review_path_for_image=simplified_review_path_for_image,
        read_simplified_records=read_records,
        write_simplified_records=write_records,
    )
    main._delete_aligned_simplified_entry(app, main_deps, row)
    assert read_records(path) == {}
    assert not tx._marker_present(tx._recovery_path(page))


def test_regenerate_healthy_commit_updates_disk_and_ui_once(tmp_path):
    from picture_capture.proofreading.simplified_review import entry_key
    page, path, review, deps = scene(tmp_path)
    original = review._simplified_page_records(page.stem)
    before = path.read_bytes()
    row = SimpleNamespace(x=10, y=20, word="head")
    class Buffer:
        def __init__(self, value):
            self.value = value
        def get(self):
            return self.value
        def set(self, value):
            self.value = value
    review.parent.entries = [row]
    review.parent.status_var = Buffer("")
    review.parent._claim_page_for_manual_edit = lambda: True
    review.row_entries = [row]
    review.vars = [Buffer("head")]
    review.simplified_vars = [Buffer("manual original")]
    review.simplified_actual_values = ["manual original"]
    review.simplified_manual_flags = [True]
    review.simplified_auto_refresh_flags = [True]
    review.active_index = -1
    review._simplified_display_from_value = lambda original, actual, manual: actual
    review._refresh_cc_simplified_comparison = lambda index: None
    review._persist_simplified_page = lambda stem: ui._persist_simplified_page(review, deps, stem)
    regen_deps = SimpleNamespace(
        simplified_entry_key=entry_key,
        simplify_text=lambda text: "converted:" + text,
        messagebox=SimpleNamespace(showerror=lambda *args, **kw: None),
    )
    ui.regenerate_simplified_current_page(review, regen_deps)
    assert path.read_bytes() != before
    assert read_records(path)["10,20"] == {
        "x": 10, "y": 20, "source_word": "head",
        "text": "converted:head", "manual": False,
    }
    assert original["10,20"]["text"] == "converted:head"
    assert [v.get() for v in review.simplified_vars] == ["converted:head"]
    assert review.simplified_actual_values == ["converted:head"]
    assert review.simplified_manual_flags == [False]
    assert review.simplified_auto_refresh_flags == [True]
    assert not review._simplified_dirty_pages
    assert not tx._marker_present(tx._recovery_path(page))
    assert review.parent.status_var.get().startswith("已重新简体化")


@pytest.mark.parametrize("opened", [True, False])
def test_main_delete_preserves_another_identical_live_marker(tmp_path, opened):
    from picture_capture.ui import main_entry_actions as main
    from picture_capture.proofreading.simplified_review import entry_key
    page, path, review, deps = scene(tmp_path)
    deps.simplified_entry_key = entry_key
    deps.tk = None
    first, second = [SimpleNamespace(x=10, y=20, word="head") for _ in range(2)]
    app = review.parent
    app.entries = [first, second]
    app.review_window = review if opened else None
    app._claim_page_for_manual_edit = lambda: True
    app._sync_entry_editor_texts = app.redraw = review.render_rows = lambda: None
    app._delete_aligned_simplified_entry = lambda row: main._delete_aligned_simplified_entry(app, deps, row)
    review._persist_simplified_page = lambda stem: ui._persist_simplified_page(review, deps, stem)
    before = path.read_bytes()
    main.delete_entry(app, deps, second)
    assert path.read_bytes() == before
    assert len(app.entries) == 1 and app.entries[0] is first
    assert review._simplified_page_records(page.stem)["10,20"]["text"] == "manual original"


def test_regenerate_keeps_raw_duplicate_group_and_does_not_claim_success(tmp_path):
    import json
    from picture_capture.proofreading.simplified_review import entry_key
    page, path, review, deps = scene(tmp_path)
    raw = json.loads(path.read_bytes())
    raw["entries"].append(dict(raw["entries"][0], text="second manual"))
    before = json.dumps(raw).encode()
    path.write_bytes(before)
    deps.simplified_entry_key = entry_key
    deps.simplify_text = lambda word: "converted"
    app = review.parent
    app.entries = review.row_entries = [SimpleNamespace(x=10, y=20, word="head")]
    app._claim_page_for_manual_edit = lambda: True
    status = []
    app.status_var = SimpleNamespace(set=status.append)
    review.vars = [SimpleNamespace(get=lambda: "head")]
    review.simplified_vars = [SimpleNamespace(get=lambda: "second manual", set=lambda _: None)]
    review.simplified_actual_values = ["second manual"]
    review.simplified_manual_flags = [True]
    review.simplified_auto_refresh_flags = [True]
    review._simplified_display_from_value = lambda original, actual, manual: actual
    review.active_index = -1
    review._refresh_cc_simplified_comparison = lambda _: None
    review._persist_simplified_page = lambda stem: ui._persist_simplified_page(review, deps, stem)
    ui.regenerate_simplified_current_page(review, deps)
    assert path.read_bytes() == before
    assert "重复" in status[-1]
    assert review.simplified_actual_values == ["second manual"]


def test_stale_main_delete_never_touches_sidecar(tmp_path):
    from picture_capture.ui import main_entry_actions as main
    from picture_capture.proofreading.simplified_review import entry_key
    _, path, review, deps = scene(tmp_path)
    deps.tk = None
    deps.simplified_entry_key = entry_key
    app = review.parent
    app.entries = []
    app.review_window = None
    app._claim_page_for_manual_edit = lambda: True
    app._sync_entry_editor_texts = app.redraw = lambda: None
    app._delete_aligned_simplified_entry = lambda row: main._delete_aligned_simplified_entry(app, deps, row)
    before = path.read_bytes()
    main.delete_entry(app, deps, SimpleNamespace(x=10, y=20, word="head"))
    assert path.read_bytes() == before
