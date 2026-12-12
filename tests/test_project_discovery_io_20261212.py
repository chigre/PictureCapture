"""Project discovery preserves ordering while avoiding unrelated file stats."""
from pathlib import Path

import pytest

from picture_capture import models


def _legacy_cover(root, candidates):
    for stem in models.PROJECT_COVER_STEMS:
        for suffix in models.PROJECT_COVER_EXTENSIONS:
            candidate = root / f"{stem}{suffix}"
            if candidate.is_file():
                return candidate
            for item in candidates:
                if (item.is_file() and item.stem.casefold() == stem.casefold()
                        and item.suffix.casefold() == suffix):
                    return item
    return None


@pytest.mark.parametrize("cover_names", [
    (),
    ("_cover.PNG",),
    ("_PROJECT_COVER.WEBP",),
    ("_cover.JPEG", "_project_cover.jpg"),
    ("_cover.png", "_project_cover.jpg"),
    ("_cover.JPEG", "_COVER.PNG", "_project_cover.jpg"),
])
def test_cover_priority_and_page_order_match_legacy(tmp_path, cover_names):
    for name in ("10.png", "2.PNG", "3.tif", "notes.txt", *cover_names):
        (tmp_path / name).touch()
    (tmp_path / "_cover.jpg").mkdir()
    (tmp_path / "1.png").mkdir()
    inventory = tuple(tmp_path.iterdir())
    for candidates in (inventory, inventory[::-1], None):
        items = tuple(tmp_path.iterdir()) if candidates is None else candidates
        assert models.project_cover_path(tmp_path, candidates=candidates) == _legacy_cover(tmp_path, items)
        assert [p.name for p in models.project_page_images(tmp_path, candidates=candidates)] == [
            "2.PNG", "3.tif", "10.png",
        ]


def test_cover_scan_does_not_stat_unrelated_pages(tmp_path, monkeypatch):
    for i in range(120):
        (tmp_path / f"{i}.png").touch()
        (tmp_path / f"{i}.txt").touch()
    inventory = tuple(tmp_path.iterdir())
    original = Path.is_file
    checked = []

    def spy(path):
        checked.append(path)
        return original(path)

    monkeypatch.setattr(Path, "is_file", spy)
    assert models.project_cover_path(tmp_path, candidates=inventory) is None
    assert len(checked) == len(models.PROJECT_COVER_STEMS) * len(models.PROJECT_COVER_EXTENSIONS)
    assert all(p.stem.casefold() in models.PROJECT_COVER_STEMS for p in checked)
    checked.clear()
    pages = models.project_page_images(tmp_path, candidates=inventory)
    assert len(pages) == 120
    assert len(checked) == 120
    assert all(p.suffix == ".png" for p in checked)


def test_direct_cover_not_in_supplied_inventory_still_wins(tmp_path):
    page = tmp_path / "1.png"
    page.touch()
    cover = tmp_path / "_cover.jpg"
    cover.touch()
    assert models.project_cover_path(tmp_path, candidates=(page,)) == cover
