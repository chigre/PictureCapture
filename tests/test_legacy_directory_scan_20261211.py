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
