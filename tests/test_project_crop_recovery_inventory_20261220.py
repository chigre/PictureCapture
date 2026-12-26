"""Recovery must discover old and new journals without stat'ing ordinary crops."""
from pathlib import Path
import pytest
from picture_capture.crop import publish


def test_project_recovery_inventory_preserves_pending_committed_and_legacy_dirs(tmp_path):
    for i in range(128):
        (tmp_path / f"crop-{i}.png").touch()
    for folder in [tmp_path, tmp_path / "old", tmp_path / ".crop-publications-0a"]:
        folder.mkdir(exist_ok=True)
        for name in [".crop-publish-b.pending.json", ".crop-publish-a.pending.json",
                     ".crop-publish-a.committed.json", "unrelated.json"]:
            (folder / name).touch()
    expected = list(publish._journals(tmp_path))
    for folder in tmp_path.iterdir():
        if folder.is_dir():
            expected.extend(publish._journals(folder))
    assert list(publish._project_journals(tmp_path)) == expected


def test_project_recovery_inventory_avoids_path_is_dir_for_regular_files(tmp_path, monkeypatch):
    for i in range(128):
        (tmp_path / f"crop-{i}.png").touch()
    lane = tmp_path / ".crop-publications-00"
    lane.mkdir()
    calls = []
    monkeypatch.setattr(publish, "_journals", lambda path: calls.append(path) or ())
    original = Path.is_dir
    def check(path):
        assert not path.name.endswith(".png"), "unnecessary per-crop stat"
        return original(path)
    monkeypatch.setattr(Path, "is_dir", check)
    assert list(publish._project_journals(tmp_path)) == []
    assert calls == [tmp_path, lane]


def test_project_recovery_inventory_preserves_directory_links_and_excludes_broken_links(tmp_path):
    target = tmp_path / "legacy"
    target.mkdir()
    (target / ".crop-publish-x.pending.json").touch()
    try:
        (tmp_path / "alias").symlink_to(target, target_is_directory=True)
        (tmp_path / "missing").symlink_to(tmp_path / "absent", target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlinks unavailable: {exc}")
    assert {p.parent.name for p in publish._project_journals(tmp_path)} == {"legacy", "alias"}
