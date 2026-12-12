"""Persisted project cards must avoid repeated scan inventories."""
from __future__ import annotations

import json
from pathlib import Path

from picture_capture.models import AppSettings
from picture_capture.project import metadata_cache as cache
from picture_capture.project.recent_projects import (
    load_recent_projects, recent_project_details, recent_project_stub_details,
)


def test_metadata_cache_first_paint_and_skip_rescan(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(cache, "user_config_root", lambda: home)
    project = tmp_path / "dictionary"
    project.mkdir()
    (project / "0001.png").write_bytes(b"sample")
    (project / "0002.png").write_bytes(b"sample")
    settings = project / "picture_capture_settings.json"
    settings.write_text(json.dumps({"dictionary_full_name": "Sample Dictionary", "image_suffix": ".png"}))
    registry = tmp_path / "recent.json"
    registry.write_text(json.dumps([{"name": "dictionary", "path": str(project),
                                     "last_page_index": 1}]))
    row = load_recent_projects(registry)[0]
    assert recent_project_stub_details(row)["image_count"] == 0
    scanned = recent_project_details(row)
    assert scanned["image_count"] == 2
    cache.store_details([scanned])
    row = load_recent_projects(registry)[0]
    first_paint = recent_project_stub_details(row)
    assert first_paint["full_name"] == "Sample Dictionary"
    assert first_paint["image_count"] == 2
    assert first_paint["position_text"] == "第 2 / 2 页"
    monkeypatch.setattr(Path, "iterdir", lambda self: (_ for _ in ()).throw(
        AssertionError("unexpected expensive scan")
    ))
    assert recent_project_details(row)["image_count"] == 2


def test_metadata_cache_invalidation_on_added_image(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    project = tmp_path / "dictionary"
    project.mkdir()
    first = project / "0001.png"
    first.write_bytes(b"image")
    scanned = recent_project_details({"path": str(project)})
    cache.store_details([scanned])
    assert cache.cached_details(project) is not None
    (project / "0002.png").write_bytes(b"image")
    assert cache.cached_details(project) is None
    assert recent_project_details({"path": str(project)})["image_count"] == 2


def test_metadata_cache_invalidated_by_settings_and_manual_clear(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    project = tmp_path / "dictionary"
    project.mkdir()
    settings = project / "picture_capture_settings.json"
    settings.write_text('{"dictionary_full_name":"Old"}')
    detail = recent_project_details({"path": str(project)})
    cache.store_details([detail])
    assert cache.cached_details(project) is not None
    settings.write_text('{"dictionary_full_name":"Changed and longer"}')
    assert cache.cached_details(project) is None
    detail = recent_project_details({"path": str(project)})
    cache.store_details([detail])
    cache.clear_cached_details(project)
    assert cache.cached_details(project) is None


def test_corrupt_metadata_index_fails_open(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path)
    (tmp_path / "project_center_metadata.json").write_text("{invalid", encoding="utf-8")
    assert cache.read_index() == {}


def test_card_batch_reuses_index_but_reloads_after_manual_clear(tmp_path, monkeypatch):
    from picture_capture.project import recent_projects

    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    roots = [tmp_path / f"dictionary-{i}" for i in range(3)]
    for root in roots:
        root.mkdir()
        (root / "0001.png").write_bytes(b"image")
    rows = [{"path": str(root), "last_page_index": 0} for root in roots]
    expected = [recent_project_details(row) for row in rows]
    cache.store_details(expected)

    read_index = cache.read_index
    reads = []
    def counted_read():
        reads.append(True)
        return read_index()
    monkeypatch.setattr(cache, "read_index", counted_read)
    assert cache.details_with_cache(rows) == expected
    assert len(reads) == 2  # one batch read and one fresh publication read

    original_details = recent_projects.recent_project_details
    original_iterdir = Path.iterdir
    scanned = []
    def counted_iterdir(path):
        if path in roots:
            scanned.append(path)
        return original_iterdir(path)
    def invalidate_after_first(row, **kwargs):
        detail = original_details(row, **kwargs)
        if row == rows[0]:
            cache.clear_cached_details(roots[1])
            (roots[2] / "0002.png").write_bytes(b"image")
        return detail
    monkeypatch.setattr(Path, "iterdir", counted_iterdir)
    monkeypatch.setattr(recent_projects, "recent_project_details", invalidate_after_first)
    refreshed = cache.details_with_cache(rows)
    assert [detail["image_count"] for detail in refreshed] == [1, 1, 2]
    assert scanned == roots[1:]
    assert cache.cached_details(roots[2])["image_count"] == 2


def test_registry_mutations_do_not_read_project_card_metadata(tmp_path, monkeypatch):
    from picture_capture.project import recent_projects

    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    roots = [tmp_path / f"project-{i}" for i in range(3)]
    for root in roots:
        root.mkdir()
        (root / "0001.png").touch()
    registry = tmp_path / "recent.json"
    rows = [{"path": str(root), "last_page_index": i, "last_page": "0001.png",
             "pinned": i == 1} for i, root in enumerate(roots)]
    recent_projects.save_recent_projects(rows, registry)
    cache.store_details([recent_project_details(row) for row in rows])
    assert all("card_cache" in row for row in load_recent_projects(registry))

    def forbidden(*args, **kwargs):
        raise AssertionError("registry write must not load or validate card metadata")

    with monkeypatch.context() as m:
        m.setattr(cache, "read_index", forbidden)
        m.setattr(cache, "cached_details", forbidden)
        touched = recent_projects.touch_recent_project(
            roots[0], registry, last_page="0002.png", last_page_index=7)
        assert touched[0]["last_page_index"] == 7
        assert touched[0]["last_page"] == "0002.png"
        assert all("card_cache" not in row for row in touched)
        pinned = recent_projects.set_recent_project_pinned(roots[2], True, registry)
        assert pinned[0]["pinned"] and pinned[1]["pinned"]
        remaining = recent_projects.remove_recent_project(roots[1], registry)
        assert {row["path"] for row in remaining} == {str(roots[0]), str(roots[2])}
        assert roots[1].is_dir()
    persisted = json.loads(registry.read_text(encoding="utf-8"))
    assert all("card_cache" not in row for row in persisted)
    assert all("card_cache" in row for row in load_recent_projects(registry))
    assert next(row for row in persisted if row["path"] == str(roots[0]))["last_page_index"] == 7


def test_metadata_store_skips_unchanged_publications_but_persists_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    (root / "0001.png").touch()
    detail = recent_project_details({"path": str(root)})
    cache.store_details([detail])
    before = cache._path().read_bytes()
    replacements, syncs = [], []
    real_replace, real_sync = cache.os.replace, cache.os.fsync

    def replace(source, destination):
        replacements.append(destination)
        return real_replace(source, destination)

    def sync(fd):
        syncs.append(fd)
        return real_sync(fd)

    monkeypatch.setattr(cache.os, "replace", replace)
    monkeypatch.setattr(cache.os, "fsync", sync)
    cache.store_details([detail])
    assert cache._path().read_bytes() == before
    assert replacements == syncs == []
    changed = dict(detail, image_count=2)
    cache.store_details([changed])
    assert cache.cached_details(root)["image_count"] == 2
    assert len(replacements) == len(syncs) == 1
    cache.store_details([dict(changed, exists=False)])
    assert cache.cached_details(root) is None
    assert len(replacements) == len(syncs) == 2
    cache.store_details([dict(changed, exists=False)])
    assert len(replacements) == len(syncs) == 2
    assert not list(cache._path().parent.glob("*.tmp"))


def test_metadata_clear_failure_preserves_index_and_removes_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    (root / "0001.png").touch()
    cache.store_details([recent_project_details({"path": str(root)})])
    before = cache._path().read_bytes()

    def fail_replace(*args):
        raise PermissionError("synthetic locked destination")

    monkeypatch.setattr(cache.os, "replace", fail_replace)
    cache.clear_cached_details(root)
    assert cache._path().read_bytes() == before
    assert not list(cache._path().parent.glob(".project-center-*.tmp"))
    assert cache.cached_details(root)["image_count"] == 1


def test_metadata_clear_missing_key_does_not_publish(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()

    def forbidden(*args):
        raise AssertionError("no-op clear must not publish")

    monkeypatch.setattr(cache.os, "replace", forbidden)
    cache.clear_cached_details(root)
    assert not cache._path().exists()


def test_invalid_metadata_fields_are_cache_misses(tmp_path):
    root = tmp_path / "dictionary"
    root.mkdir()
    for detail in (
        {"image_count": True},
        {"image_count": -1},
        {"image_count": "2"},
        {"image_count": 2, "preview_path": []},
        {"image_count": 2, "full_name": {"bad": "type"}},
    ):
        index = {str(root): {"identity": cache.identity(root), "detail": detail}}
        assert cache.cached_details(root, index) is None
    valid = {"image_count": 0, "full_name": "Dictionary", "preview_path": ""}
    index = {str(root): {"identity": cache.identity(root), "detail": valid}}
    assert cache.cached_details(root, index) == valid


def test_missing_project_never_becomes_valid_cache_hit(tmp_path):
    root = tmp_path / "missing"
    index = {str(root): {"identity": cache.identity(root),
                         "detail": {"image_count": 0}}}
    assert cache.cached_details(root, index) is None


def test_metadata_store_and_clear_use_same_durable_writer(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    detail = recent_project_details({"path": str(root)})
    syncs = []
    real_sync = cache.os.fsync

    def sync(fd):
        syncs.append(fd)
        return real_sync(fd)

    monkeypatch.setattr(cache.os, "fsync", sync)
    cache.store_details([detail])
    cache.clear_cached_details(root)
    assert len(syncs) == 2
    assert cache.cached_details(root) is None
    assert not list(cache._path().parent.glob(".project-center-*.tmp"))


def test_metadata_publish_reads_index_inside_shared_lock(tmp_path, monkeypatch):
    from contextlib import contextmanager

    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    roots = [tmp_path / "first", tmp_path / "second"]
    for root in roots:
        root.mkdir()
    details = [recent_project_details({"path": str(root)}) for root in roots]
    cache.store_details(details[:1])
    real_lock = cache._index_lock
    entered = []

    @contextmanager
    def competing_writer(path):
        # Model a writer committing immediately before this one acquires
        # the lock; reading before acquisition would lose that update.
        with real_lock(path):
            projects = cache.read_index()
            projects[str(roots[1])] = {
                "identity": cache.identity(roots[1]),
                "detail": {k: details[1][k] for k in cache.FIELDS},
            }
            cache._write_index(path, projects)
            entered.append(True)
            yield

    monkeypatch.setattr(cache, "_index_lock", competing_writer)
    cache.store_details([dict(details[0], image_count=3)])
    assert entered
    assert cache.cached_details(roots[0])["image_count"] == 3
    assert cache.cached_details(roots[1]) is not None
    cache.clear_cached_details(roots[0])
    assert cache.cached_details(roots[0]) is None
    assert cache.cached_details(roots[1]) is not None


def test_metadata_lock_contention_is_nonfatal(tmp_path, monkeypatch):
    from contextlib import contextmanager

    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    detail = recent_project_details({"path": str(root)})
    cache.store_details([detail])
    before = cache._path().read_bytes()

    @contextmanager
    def busy(path):
        raise TimeoutError("synthetic contention")
        yield

    monkeypatch.setattr(cache, "_index_lock", busy)
    cache.store_details([dict(detail, image_count=3)])
    cache.clear_cached_details(root)
    assert cache._path().read_bytes() == before


def test_metadata_changed_during_scan_not_published(tmp_path, monkeypatch):
    from picture_capture.project import recent_projects

    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    (root / "0001.png").touch()
    original = recent_projects.recent_project_details

    def scan_then_change(row, **kwargs):
        detail = original(row, **kwargs)
        (root / "0002.png").touch()
        return detail

    monkeypatch.setattr(recent_projects, "recent_project_details", scan_then_change)
    assert cache.details_with_cache([{"path": str(root)}])[0]["image_count"] == 1
    assert cache.cached_details(root) is None
    monkeypatch.setattr(recent_projects, "recent_project_details", original)
    assert cache.details_with_cache([{"path": str(root)}])[0]["image_count"] == 2
    assert cache.cached_details(root)["image_count"] == 2


def test_metadata_changed_before_publication_not_published(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    (root / "0001.png").touch()
    detail = recent_project_details({"path": str(root)})
    observed = {str(root): cache.identity(root)}
    (root / "0002.png").touch()
    # This test exercises changed stat identity, not the OS's timing of
    # directory-entry notifications. Windows may defer the latter.
    # The separate directory-witness test covers unchanged stat identity.
    import os
    info = root.stat()
    os.utime(root, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))
    assert cache.identity(root) != observed[str(root)]
    cache.store_details([detail], observed=observed)
    assert cache.cached_details(root) is None


def test_metadata_same_size_same_mtime_settings_replacement(tmp_path, monkeypatch):
    import os

    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    settings = root / "picture_capture_settings.json"
    settings.write_text('{"dictionary_full_name":"Old"}', encoding="utf-8")
    cache.store_details([recent_project_details({"path": str(root)})])
    old = settings.stat()
    replacement = root / "replacement"
    replacement.write_text('{"dictionary_full_name":"New"}', encoding="utf-8")
    os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
    os.replace(replacement, settings)
    # Restore directory time too; the settings identity is independently
    # required even on filesystems whose directory mtime was preserved.
    assert settings.stat().st_size == old.st_size
    assert settings.stat().st_mtime_ns == old.st_mtime_ns
    assert cache.cached_details(root) is None


def test_recent_registry_ignores_untrusted_transient_card_and_bad_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    registry = tmp_path / "recent.json"
    registry.write_text(json.dumps([
        {"path": 123},
        {"path": "bad\u0000path"},
        {"path": []},
        {"path": str(root), "name": "Dictionary",
         "card_cache": {"version": 1, "image_count": "not-a-number"}},
    ]), encoding="utf-8")
    rows = load_recent_projects(registry)
    assert len(rows) == 1
    assert "card_cache" not in rows[0]
    assert recent_project_stub_details(rows[0])["image_count"] == 0
    assert recent_project_details(rows[0])["exists"]


def test_recent_resume_index_is_consistent_for_corrupt_values(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    for invalid in (float("inf"), float("-inf"), float("nan"), "invalid", True, -20, []):
        row = {"path": str(root), "last_page_index": invalid}
        assert recent_project_stub_details(row)["last_page_index"] == -1
        assert recent_project_details(row)["last_page_index"] == -1
    row = {"path": str(root), "last_page_index": "2"}
    assert recent_project_stub_details(row)["last_page_index"] == 2
    assert recent_project_details(row)["last_page_index"] == 2


def test_directory_witness_detects_cold_scan_change_with_unchanged_stat(tmp_path, monkeypatch):
    from picture_capture.project import recent_projects

    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    monkeypatch.setattr(cache, "_NEEDS_DIRECTORY_WITNESS", True)
    root = tmp_path / "dictionary"
    root.mkdir()
    (root / "0001.png").touch()
    fixed = cache.identity(root)
    monkeypatch.setattr(cache, "identity", lambda path: fixed)
    original = recent_projects.recent_project_details

    def scan_then_change(row, **kwargs):
        detail = original(row, **kwargs)
        (root / "0002.png").touch()
        return detail

    monkeypatch.setattr(recent_projects, "recent_project_details", scan_then_change)
    assert cache.details_with_cache([{"path": str(root)}])[0]["image_count"] == 1
    assert cache.cached_details(root) is None
    monkeypatch.setattr(recent_projects, "recent_project_details", original)
    assert cache.details_with_cache([{"path": str(root)}])[0]["image_count"] == 2
    assert cache.cached_details(root)["image_count"] == 2

    def forbidden(*args):
        raise AssertionError("hot cache must not enumerate directory names")

    monkeypatch.setattr(cache, "_directory_names", forbidden)
    assert cache.details_with_cache([{"path": str(root)}])[0]["image_count"] == 2


def test_directory_witness_rechecked_before_publication(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "user_config_root", lambda: tmp_path / "home")
    root = tmp_path / "dictionary"
    root.mkdir()
    (root / "0001.png").touch()
    detail = recent_project_details({"path": str(root)})
    fixed = cache.identity(root)
    names = cache._directory_names(root)
    monkeypatch.setattr(cache, "identity", lambda path: fixed)
    (root / "0002.png").touch()
    cache.store_details([detail], observed={str(root): fixed},
                        directory_witnesses={str(root): names})
    assert cache.cached_details(root) is None
