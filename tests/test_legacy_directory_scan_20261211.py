"""Legacy directory lookups must stay fresh and preserve case resolution."""
from pathlib import Path

import pytest

from picture_capture.persistence import project_storage as storage
from picture_capture.runtime import environment


def test_clean_legacy_detection_scans_once_without_statting_images(tmp_path, monkeypatch):
    for index in range(100):
        (tmp_path / f"page{index}.jpg").touch()
    real_iterdir, real_is_file = Path.iterdir, Path.is_file
    scans, image_checks = [], []

    def iterdir(path):
        if path == tmp_path:
            scans.append(path)
        return real_iterdir(path)

    def is_file(path):
        if path.parent == tmp_path and path.suffix == ".jpg":
            image_checks.append(path)
        return real_is_file(path)

    monkeypatch.setattr(Path, "iterdir", iterdir)
    monkeypatch.setattr(Path, "is_file", is_file)
    assert not storage.has_legacy_project_data(tmp_path)
    assert scans == [tmp_path] and image_checks == []
    assert storage._legacy_page_artifacts(tmp_path) == []
    assert image_checks == []


@pytest.mark.parametrize("name,is_directory,expected", [
    ("qT", True, True),
    ("_REPLACE.TXT", False, True),
    ("page.PDIC", False, True),
    ("page.PPP", True, False),
    ("PicDic_index_a.txt", False, True),
    ("all_pdic_backup_a.txt", True, True),
    ("page.jpg", False, False),
])
def test_legacy_detection_reflects_additions_and_removals(tmp_path, name, is_directory, expected):
    assert not storage.has_legacy_project_data(tmp_path)
    path = tmp_path / name
    if is_directory:
        path.mkdir()
    else:
        path.touch()
    assert storage.has_legacy_project_data(tmp_path) is expected
    if is_directory:
        path.rmdir()
    else:
        path.unlink()
    assert not storage.has_legacy_project_data(tmp_path)


def test_casefold_lookup_exact_priority_ambiguity_and_freshness(tmp_path):
    first = tmp_path / "qT"
    first.mkdir()
    assert environment.case_insensitive_child(tmp_path, "QT").samefile(first)
    second = tmp_path / "qt"
    if second.exists():
        pytest.skip("filesystem is case-insensitive")
    second.mkdir()
    assert environment.case_insensitive_child(tmp_path, "QT") is None
    assert not storage.has_legacy_project_data(tmp_path)
    exact = tmp_path / "QT"
    exact.mkdir()
    assert environment.case_insensitive_child(tmp_path, "QT") == exact
    assert storage.has_legacy_project_data(tmp_path)
    exact.rmdir()
    second.rmdir()
    assert environment.case_insensitive_child(tmp_path, "QT") == first
    first.rmdir()
    assert environment.case_insensitive_child(tmp_path, "QT") is None


def test_artifact_inventory_retains_sorted_files_not_directories(tmp_path):
    names = ["z.PPP", "A.pdic", "b.PDIC"]
    for name in names:
        (tmp_path / name).touch()
    (tmp_path / "ignored.ppp").mkdir()
    (tmp_path / "scan.jpg").touch()
    assert [p.name for p in storage._legacy_page_artifacts(tmp_path)] == sorted(names, key=str.casefold)


def test_backup_name_matching_agrees_with_native_glob(tmp_path):
    (tmp_path / "PICDIC_INDEX_1.TXT").touch()
    assert storage.has_legacy_project_data(tmp_path) == bool(list(tmp_path.glob("PicDic_index_*.txt")))


def test_managed_root_does_not_report_legacy_artifacts(tmp_path):
    (tmp_path / "page.PDIC").touch()
    storage.ensure_project_storage(tmp_path, "test")
    assert not storage.has_legacy_project_data(tmp_path)

def test_scoped_lookup_reuses_names_and_invalidates_after_directory_change(tmp_path, monkeypatch):
    import os
    for i in range(20):
        (tmp_path / f"page{i}.png").touch()
    original = os.scandir
    scans = []

    def counted(path):
        if Path(path) == tmp_path:
            scans.append(path)
        return original(path)

    monkeypatch.setattr(os, "scandir", counted)
    cache = {}
    for start in (0, 8, 16):
        with environment.casefold_lookup_scope(cache):
            for i in range(start, min(start + 8, 20)):
                assert environment.case_insensitive_child(tmp_path, f"page{i}.pdic") is None
    assert len(scans) == 1
    # Force a different directory timestamp even on coarse-timestamp filesystems.
    old = tmp_path.stat()
    added = tmp_path / "page8.PDIC"
    added.touch()
    os.utime(tmp_path, ns=(old.st_atime_ns, old.st_mtime_ns + 2_000_000_000))
    with environment.casefold_lookup_scope(cache):
        assert environment.case_insensitive_child(tmp_path, "page8.pdic").samefile(added)
        assert environment.case_insensitive_child(tmp_path, "missing.ppp") is None
    assert len(scans) == 2  # the missing PPP lookup must revalidate the inventory
    old = tmp_path.stat()
    added.unlink()
    os.utime(tmp_path, ns=(old.st_atime_ns, old.st_mtime_ns + 2_000_000_000))
    with environment.casefold_lookup_scope(cache):
        assert environment.case_insensitive_child(tmp_path, "page8.pdic") is None
    before = len(scans)
    assert environment.case_insensitive_child(tmp_path, "outside.ppp") is None
    assert len(scans) == before + 1


def test_scoped_lookup_does_not_cache_unstable_inventory(tmp_path, monkeypatch):
    original = environment._directory_identity
    actual = original(tmp_path)
    calls = []
    def unstable(path):
        calls.append(path)
        return actual if len(calls) == 1 else (*actual, 1)
    monkeypatch.setattr(environment, "_directory_identity", unstable)
    cache = {}
    with environment.casefold_lookup_scope(cache):
        assert environment.case_insensitive_child(tmp_path, "missing.pdic") is None
    assert len(calls) == 2
    assert cache == {}


def test_page_metadata_scan_releases_scope_and_reuses_inventory(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace
    from picture_capture.ui import page_index_workflow as workflow

    monkeypatch.setattr(workflow, "monotonic", lambda: 0.0)
    for i in range(19):
        (tmp_path / f"page{i}.png").touch()
    original = os.scandir
    scans, queue, results = [], [], []
    def counted(path):
        if Path(path) == tmp_path:
            scans.append(path)
        return original(path)
    monkeypatch.setattr(os, "scandir", counted)
    view = SimpleNamespace(
        project=SimpleNamespace(images=list(tmp_path.glob("*.png"))),
        _page_meta_generation=7, _page_meta_job=None,
    )
    view.after = lambda delay, callback: queue.append(callback) or "job"
    view._refresh_page_metadata_step = lambda g, s: workflow._refresh_page_metadata_step(view, None, g, s)
    view._update_page_row = lambda i: results.append(environment.case_insensitive_child(tmp_path, f"page{i}.pdic"))
    scans.clear()
    view._refresh_page_metadata_step(7, 0)
    assert len(results) == 8 and len(scans) == 1
    assert environment._directory_lookup_cache.get() is None
    queue.pop(0)()
    queue.pop(0)()
    assert len(results) == 19 and len(scans) == 1
    assert "_page_meta_directory_index" not in view.__dict__
    assert view._page_meta_job is None
    view._refresh_page_metadata_step(6, 0)
    assert len(results) == 19

    def fail(index):
        raise RuntimeError("row failed")
    view._update_page_row = fail
    with pytest.raises(RuntimeError, match="row failed"):
        view._refresh_page_metadata_step(7, 0)
    assert "_page_meta_directory_index" not in view.__dict__
    assert environment._directory_lookup_cache.get() is None


def test_page_metadata_scan_yields_after_a_slow_row_without_losing_progress(monkeypatch):
    from types import SimpleNamespace

    from picture_capture.ui import page_index_workflow as workflow

    now = 0.0
    rows, queue = [], []

    def read_row(index):
        nonlocal now
        rows.append(index)
        now += 0.009

    monkeypatch.setattr(workflow, "monotonic", lambda: now, raising=False)
    view = SimpleNamespace(
        project=SimpleNamespace(images=[1, 2, 3]),
        _page_meta_generation=1,
        _page_meta_job=None,
        _update_page_row=read_row,
        after=lambda delay, callback: queue.append((delay, callback)) or "job",
    )
    view._refresh_page_metadata_step = lambda g, s: workflow._refresh_page_metadata_step(view, None, g, s)

    view._refresh_page_metadata_step(1, 0)
    assert rows == [0]
    delay, resume = queue.pop(0)
    assert delay >= 8
    resume()
    assert rows == [0, 1]
    queue.pop(0)[1]()
    assert rows == [0, 1, 2]
    assert not queue and view._page_meta_job is None
    assert "_page_meta_directory_index" not in vars(view)


@pytest.mark.parametrize("terminal", ["editor", "worker-ended", "closed", "dismissed"])
def test_metadata_sweep_yields_to_first_review_editor_without_dropping_rows(monkeypatch, terminal):
    from types import SimpleNamespace
    from picture_capture.ui import page_index_workflow as workflow

    monkeypatch.setattr(workflow, "monotonic", lambda: 0.0)
    rows, callbacks = [], []
    active = True
    review = SimpleNamespace(vars=[], _review_render_worker_key="review-render-1",
                             _prefetch_closed=False)
    view = SimpleNamespace(
        project=SimpleNamespace(images=list(range(20))), review_window=review,
        _page_meta_generation=1, _page_meta_job=None,
        _update_page_row=rows.append,
        _ui_worker_key_active=lambda key: active and key == "review-render-1",
        after=lambda delay, callback: callbacks.append((delay, callback)) or "job",
    )
    view._refresh_page_metadata_step = lambda g, s: workflow._refresh_page_metadata_step(
        view, None, g, s,
    )
    view._refresh_page_metadata_step(1, 0)
    assert rows == [0]
    delay, resume = callbacks.pop(0)
    assert delay == 48
    resume()
    assert rows == [0, 1]  # independent metadata still makes progress
    _, resume = callbacks.pop(0)
    if terminal == "editor":
        review.vars = [object()]  # real first editor now exists
    elif terminal == "worker-ended":
        active = False
    elif terminal == "closed":
        review._prefetch_closed = True
    else:
        view.review_window = None
    resume()
    assert rows == list(range(10))
    while callbacks:
        delay, callback = callbacks.pop(0)
        assert delay == 12
        callback()
    assert rows == list(range(20))
    assert view._page_meta_job is None
    assert "_page_meta_directory_index" not in view.__dict__


def test_one_legacy_primary_inventory_per_observation_and_fresh_new_route(tmp_path, monkeypatch):
    from picture_capture.io.formats import pdic_path
    from picture_capture.ui.page_load_freshness import page_load_source_stamp

    page = tmp_path / "page0.png"
    page.write_bytes(b"scan fixture identity only")
    for index in range(1, 250):
        (tmp_path / f"page{index}.png").touch()
    scans = []
    real_scandir = environment.os.scandir

    def counted(path):
        if Path(path) == tmp_path:
            scans.append(path)
        return real_scandir(path)

    monkeypatch.setattr(environment.os, "scandir", counted)
    def observe():
        return page_load_source_stamp(
            page, tmp_path, pdic_path=pdic_path,
            ppp_read_path=storage.ppp_read_path_for_image,
            ocr_root=storage.ocr_cache_root,
        )
    first = observe()
    assert first is not None and first[1][1:] == first[2][1:] == (None,)
    assert len(scans) == 1, "both missing legacy sidecars share one directory inventory"

    # The scope must not survive into the next independent observation.
    new_pdic = page.with_suffix(".PDIC")
    new_pdic.write_text("詞#1#2#3#4#page0#@#@\n", encoding="utf-8")
    second = observe()
    assert second is not None and second != first
    assert Path(second[1][0]).samefile(new_pdic)
    new_pdic.unlink()
    third = observe()
    assert third == first


def test_legacy_backup_pattern_checks_skip_scan_inventory(tmp_path, monkeypatch):
    for i in range(300):
        (tmp_path / f"scan{i}.PNG").touch()
    (tmp_path / "notes.txt").touch()
    original = Path.match
    calls = []
    def observe(path, pattern, *args, **kwargs):
        calls.append(path.name)
        return original(path, pattern, *args, **kwargs)
    monkeypatch.setattr(Path, "match", observe)
    assert not storage.has_legacy_project_data(tmp_path)
    assert calls == ["notes.txt", "notes.txt"]
    (tmp_path / "all_pdic_backup_1.txt").mkdir()
    assert storage.has_legacy_project_data(tmp_path)
