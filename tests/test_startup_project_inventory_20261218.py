"""Fresh project directory enumeration and same-read settings/Profile identity."""
import json
from pathlib import Path

import pytest
from PIL import Image

from picture_capture import models
from picture_capture.profile import settings_model


def test_native_scan_matches_explicit_candidates_and_retains_order(tmp_path):
    for name in ("頁10.PNG", "頁2.png", "_cover.jpg", "_project_cover.PNG",
                 ".hidden.png", "a.tif", "ignore.txt"):
        (tmp_path / name).touch()
    (tmp_path / "directory.png").mkdir()
    actual = models.project_page_images(tmp_path)
    assert actual == models.project_page_images(tmp_path, candidates=tuple(tmp_path.iterdir()))
    assert {p.name for p in actual} == {"頁10.PNG", "頁2.png", ".hidden.png", "a.tif"}
    assert actual.index(tmp_path / "頁2.png") < actual.index(tmp_path / "頁10.PNG")


def test_native_scan_resolves_links_and_excludes_dangling_and_directory_links(tmp_path):
    (tmp_path / "scan.png").touch()
    (tmp_path / "folder").mkdir()
    try:
        (tmp_path / "linked.png").symlink_to(tmp_path / "scan.png")
        (tmp_path / "broken.png").symlink_to(tmp_path / "absent")
        (tmp_path / "folder.png").symlink_to(tmp_path / "folder", target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlinks unavailable: {exc}")
    assert {p.name for p in models.project_page_images(tmp_path)} == {"scan.png", "linked.png"}
    assert models.project_page_images(tmp_path) == models.project_page_images(
        tmp_path, candidates=tuple(tmp_path.iterdir()))


def test_native_inventory_avoids_per_regular_page_path_stat(tmp_path, monkeypatch):
    for i in range(50):
        (tmp_path / f"page{i}.png").touch()
    original, calls = Path.is_file, []
    def observe(path):
        calls.append(path)
        return original(path)
    monkeypatch.setattr(Path, "is_file", observe)
    assert len(models.project_page_images(tmp_path)) == 50
    assert calls == []
    assert len(models.project_page_images(tmp_path, candidates=tuple(tmp_path.iterdir()))) == 50
    assert len(calls) == 50


def test_native_inventory_is_fresh_and_keeps_cover_hook(tmp_path, monkeypatch):
    first = tmp_path / "first.png"
    first.touch()
    assert models.project_page_images(tmp_path) == [first]
    first.unlink()
    second = tmp_path / "second.png"
    second.touch()
    assert models.project_page_images(tmp_path) == [second]
    assert models.project_page_images(tmp_path / "missing") == []
    monkeypatch.setattr(models, "is_project_cover_image", lambda path: True)
    assert models.project_page_images(tmp_path) == []


@pytest.mark.parametrize("raw, present", [({}, False), ({"dictionary_profile_id": " "}, False),
    ({"dictionary_profile_id": "latin_structured_symbols"}, True),
    ({"dictionary_profile_id": "latin_structured_symbols", "guide_opacity": 25}, True)])
def test_settings_snapshot_matches_native_migration_and_reads_once(tmp_path, monkeypatch, raw, present):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    expected = models.AppSettings.from_json(path)
    original, calls = Path.read_text, []
    def observe(self, *args, **kwargs):
        calls.append(self)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", observe)
    result, flag = settings_model.read_project_settings_snapshot(models.AppSettings, path)
    assert result == expected and flag is present
    assert calls == [path]


def test_project_open_uses_one_settings_read_and_preserves_profile(tmp_path, monkeypatch):
    from picture_capture.persistence.project_storage import settings_path
    from picture_capture.profile import dictionary
    with Image.new("RGB", (24, 36), "white") as image:
        image.save(tmp_path / "0001.png")
    path = settings_path(tmp_path)
    models.AppSettings(dictionary_profile_id="latin_structured_symbols").to_json(path)
    original, calls = Path.read_text, []
    def observe(self, *args, **kwargs):
        if self == path:
            calls.append(self)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", observe)
    def unexpected(*args, **kwargs):
        pytest.fail("persisted Profile must not use the fallback")
    monkeypatch.setattr(dictionary, "project_profile_preset_id", unexpected)
    state = models.ProjectState.open(tmp_path)
    assert state.settings.dictionary_profile_id == "latin_structured_symbols"
    assert calls == [path]


def test_custom_settings_loader_remains_authoritative(tmp_path, monkeypatch):
    replacement = models.AppSettings()
    class Alternate:
        @classmethod
        def from_json(cls, path):
            return replacement
    assert settings_model.read_project_settings_snapshot(Alternate, tmp_path / "none") is None
    monkeypatch.setattr(models.AppSettings, "from_json", classmethod(lambda cls, path: replacement))
    assert settings_model.read_project_settings_snapshot(models.AppSettings, tmp_path / "none") is None


def test_managed_reopen_does_not_recreate_qt_leaves_twice(tmp_path, monkeypatch):
    from picture_capture import __version__
    from picture_capture.persistence.project_storage import ensure_project_storage, qt_root
    tmp_path = tmp_path.resolve()
    with Image.new("RGB", (24, 36), "white") as image:
        image.save(tmp_path / "0001.png")
    ensure_project_storage(tmp_path, __version__)
    qt = qt_root(tmp_path)
    leaves = {qt / name for name in ("PaddleOCR", "PSW", "PWW", "PIC", "PicDic")}
    # Missing managed leaves are still recreated by the authoritative ensure.
    (qt / "PSW").rmdir()
    mkdir, calls = Path.mkdir, []
    def observe(path, *args, **kwargs):
        if path in leaves:
            calls.append(path)
        return mkdir(path, *args, **kwargs)
    monkeypatch.setattr(Path, "mkdir", observe)
    state = models.ProjectState.open(tmp_path)
    assert state.images == [tmp_path / "0001.png"]
    assert set(calls) == leaves and len(calls) == len(leaves)
    assert all(path.is_dir() for path in leaves)


def test_legacy_reopen_still_creates_all_qt_leaves(tmp_path):
    from picture_capture.persistence.project_storage import (
        qt_root, is_managed_project, LEGACY_SETTINGS_FILENAME,
    )
    with Image.new("RGB", (24, 36), "white") as image:
        image.save(tmp_path / "0001.png")
    models.AppSettings().to_json(tmp_path / LEGACY_SETTINGS_FILENAME)
    models.ProjectState.open(tmp_path)
    assert not is_managed_project(tmp_path)
    assert all((qt_root(tmp_path) / name).is_dir()
               for name in ("PaddleOCR", "PSW", "PWW", "PIC", "PicDic"))


def test_native_cover_name_filter_preserves_case_and_custom_policies(tmp_path, monkeypatch):
    from picture_capture.project import page_discovery
    names = ("_COVER.PNG", "_project_COVER.JpG", "_cover.backup.png",
             "page2.PNG", "page10.png", ".png", "_cover.tif")
    for name in names:
        (tmp_path / name).touch()
    native = models.project_page_images(tmp_path)
    assert native == models.project_page_images(tmp_path, candidates=tuple(tmp_path.iterdir()))
    assert {path.name for path in native} == {
        "_cover.backup.png", "page2.PNG", "page10.png", "_cover.tif"
    }
    monkeypatch.setattr(models, "PROJECT_COVER_STEMS", ("page2",))
    custom = models.project_page_images(tmp_path)
    assert custom == models.project_page_images(tmp_path, candidates=tuple(tmp_path.iterdir()))
    assert tmp_path / "page2.PNG" not in custom
    monkeypatch.setattr(page_discovery, "is_project_cover_image", lambda *a, **kw: True)
    assert models.project_page_images(tmp_path) == []


def test_native_cover_filter_still_calls_authoritative_predicate_for_matches(tmp_path):
    from picture_capture.project import page_discovery
    for name in ("page1.png", "page2.png", "_COVER.PNG"):
        (tmp_path / name).touch()
    calls = []
    def observe(path):
        calls.append(path.name)
        return models.is_project_cover_image(path)
    result = page_discovery.project_page_images(
        tmp_path, image_extensions=models.IMAGE_EXTENSIONS, is_cover_fn=observe,
        natural_key_fn=models.natural_text_key, native_cover_names=models._NATIVE_COVER_NAMES,
    )
    assert [path.name for path in result] == ["page1.png", "page2.png"]
    assert calls == ["_COVER.PNG"]


@pytest.mark.parametrize("value", [None, "", 0, 12, "頁02.PNG", "頁٢.PNG", "頁２.PNG",
    "A2b10", "ß9", "²2", "𠯩12", "00", "1.2.3", "0" * 20 + "8"])
def test_natural_sort_key_matches_original_unicode_contract(value):
    import re
    from picture_capture.project.page_discovery import natural_text_key
    parts = re.split(r"(\d+)", str(value or "").casefold())
    expected = tuple((0, int(part)) if part.isdecimal() else (1, part)
                     for part in parts if part)
    assert natural_text_key(value) == expected
