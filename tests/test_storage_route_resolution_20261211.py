"""Storage route resolution must be fresh and preserve SECTION precedence."""
import json
from pathlib import Path

import pytest

from picture_capture.persistence import project_storage as storage


@pytest.mark.parametrize("managed", [False, True])
def test_route_helpers_check_manifest_once_per_operation(tmp_path, monkeypatch, managed):
    page = tmp_path / "page.png"
    page.touch()
    if managed:
        storage.ensure_project_storage(tmp_path, "test")
    base = storage.storage_root(tmp_path) if managed else tmp_path
    section = base / ("data" if managed else "QT") / "PageSections" / "page.json"
    ppp = base / "data" / "PPP" / "page.ppp" if managed else page.with_suffix(".ppp")
    exports = base / "output" / "exports" if managed else tmp_path
    training = base / "output" / "TrainingExports" if managed else tmp_path / "TrainingExports"
    calls = []
    original = storage.is_managed_project

    def observed(root):
        calls.append(root)
        return original(root)

    monkeypatch.setattr(storage, "is_managed_project", observed)
    operations = (
        (storage.page_sections_path_for_image, page, section),
        (storage.page_sections_read_path_for_image, page, section),
        (storage.migrated_page_sections_path_for_image, page, None),
        (storage.ppp_write_path_for_image, page, ppp),
        (storage.ppp_read_path_for_image, page, ppp),
        (storage.exports_root, tmp_path, exports),
        (storage.training_exports_root, tmp_path, training),
    )
    for fn, arg, expected in operations:
        calls.clear()
        assert fn(arg) == expected, fn.__name__
        assert calls == [tmp_path], fn.__name__
    assert exports.is_dir() and training.is_dir()


def test_section_fallback_and_canonical_zero_marker_keep_precedence(tmp_path):
    page = tmp_path / "page.png"
    page.touch()
    storage.ensure_project_storage(tmp_path, "test")
    historical = storage.storage_root(tmp_path) / "QT" / "pAgEsEcTiOnS" / "page.json"
    historical.parent.mkdir()
    historical.write_text('{"sections": [{"old": true}]}', encoding="utf-8")
    original = historical.read_bytes()
    canonical = storage.page_sections_path_for_image(page)
    assert storage.page_sections_read_path_for_image(page).samefile(historical)
    assert storage.migrated_page_sections_path_for_image(page).samefile(historical)
    canonical.write_text('{"sections": []}', encoding="utf-8")
    assert storage.page_sections_read_path_for_image(page) == canonical
    assert historical.read_bytes() == original
    canonical.unlink()
    assert storage.page_sections_read_path_for_image(page).samefile(historical)
    historical.unlink()
    historical.mkdir()  # historical fallback must be a regular file
    assert storage.migrated_page_sections_path_for_image(page) is None
    assert storage.page_sections_read_path_for_image(page) == canonical


def test_route_is_rechecked_after_manifest_replacement(tmp_path):
    page = tmp_path / "page.png"
    page.touch()
    storage.ensure_project_storage(tmp_path, "test")
    root = storage.storage_root(tmp_path)
    manifest = storage.manifest_path(tmp_path)
    original = manifest.read_bytes()
    assert storage.ppp_read_path_for_image(page) == root / "data" / "PPP" / "page.ppp"
    replacement = manifest.with_name("replacement.json")
    replacement.write_text(json.dumps({"format_version": 0}), encoding="utf-8")
    storage.os.replace(replacement, manifest)
    assert storage.ppp_read_path_for_image(page) == page.with_suffix(".ppp")
    assert storage.page_sections_read_path_for_image(page) == tmp_path / "QT" / "PageSections" / "page.json"
    replacement.write_bytes(original)
    storage.os.replace(replacement, manifest)
    assert storage.ppp_read_path_for_image(page) == root / "data" / "PPP" / "page.ppp"
    assert storage.page_sections_read_path_for_image(page) == root / "data" / "PageSections" / "page.json"


@pytest.mark.parametrize("error", [PermissionError, FileNotFoundError, OSError])
def test_transient_manifest_read_failure_is_not_cached(tmp_path, monkeypatch, error):
    storage.ensure_project_storage(tmp_path, "test")
    path = storage.manifest_path(tmp_path)
    storage.clear_managed_manifest_cache()
    original = Path.read_text
    before = path.stat()
    calls = []

    def read(p, *args, **kwargs):
        if p == path:
            calls.append(p)
            if len(calls) == 1:
                raise error("injected transient read failure")
        return original(p, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    assert not storage.is_managed_project(tmp_path)
    assert storage._parse_managed_manifest_cached.cache_info().currsize == 0
    assert storage.is_managed_project(tmp_path)
    assert storage.is_managed_project(tmp_path)
    assert calls == [path, path]
    after = path.stat()
    assert (before.st_ino, before.st_mtime_ns, before.st_ctime_ns) == (
        after.st_ino, after.st_mtime_ns, after.st_ctime_ns,
    )


@pytest.mark.parametrize("raw", ["bad json", "[]", '{"format":"picture_capture_project","format_version":1}'])
def test_stable_invalid_manifest_result_still_cached(tmp_path, raw):
    path = storage.manifest_path(tmp_path)
    path.parent.mkdir()
    path.write_text(raw, encoding="utf-8")
    storage.clear_managed_manifest_cache()
    assert not storage.is_managed_project(tmp_path)
    assert not storage.is_managed_project(tmp_path)
    assert storage._parse_managed_manifest_cached.cache_info().hits == 1
