"""Startup targeting preserves historical first-match and fallback semantics."""
from pathlib import Path

import pytest

from picture_capture.ui.startup_page_target import startup_page_index


@pytest.mark.parametrize("target,index,expected", [
    ("page2.png", 0, 2), ("page2.tif", 0, 2), ("page2", 0, 2),
    ("folder/page2.png", 0, 2), ("page0.JPG", 2, 0),
    ("page0.jpg", 2, 0), ("PAGE2.png", 1, 1), ("missing", "3", 3),
    ("", "2", 2), (None, 3, 3), ("missing", -1, 0),
    ("missing", 4, 0), ("missing", "bad", 0), ("missing", None, 0),
    ("頁𠯩.png", 0, 3), ("page0.tif", 1, 0),
])
def test_startup_saved_target(target,index,expected):
    pages=list(map(Path,["page0.jpg","page0.tif","page2.png","頁𠯩.png"]))
    assert startup_page_index(pages,target,index)==expected


def test_first_stem_match_remains_ahead_of_later_exact_filename():
    pages=list(map(Path,["same.jpg","same.png"]))
    assert startup_page_index(pages,"same.png",1)==0


def test_injected_path_factory_keeps_legacy_call_order():
    pages=list(map(Path,["a.png","b.png","c.png"]))
    calls=[]
    def factory(value):
        calls.append(value)
        return Path(value)
    assert startup_page_index(pages,"c.png",0,path_type=factory)==2
    assert calls==["c.png","c.png"]


def test_native_target_stem_parsed_once(monkeypatch):
    pages=[Path(f"p{i}.png") for i in range(1000)]
    original=Path.stem.fget
    seen=[]
    def stem(self):
        if self.name=="missing.png":
            seen.append(self)
        return original(self)
    monkeypatch.setattr(Path,"stem",property(stem))
    assert startup_page_index(pages,"missing.png",999)==999
    assert len(seen)==1
