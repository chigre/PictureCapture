"""Sparse status restoration retains legacy matching and corruption behavior."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from picture_capture.ui import word_fill_status_workflow as status


@pytest.mark.parametrize("raw", [
    {},
    {"p1": {"line_count": 4, "word_count": 2}},
    {"p1": {"state": "stale", "line_count": 1, "word_count": 2},
     "unknown": {"state": "mismatch", "line_count": 1, "word_count": 0}},
    {"p1": {"state": "no_data", "line_count": 1, "word_count": 0},
     "p2": {"state": "mismatch", "line_count": 3, "word_count": 1}},
    {"p1": {"line_count": "bad"}, "p2": "not a record", "p3": {"line_count": -2}},
    {"p1": {"line_count": 3, "word_count": 2, "state": "legacy",
            "source": "TXT"}, "p4": {"line_count": 2, "word_count": 2}},
    {"p1": {"line_count": 1e100, "word_count": 0}},
    {"p2": {"line_count": 4, "word_count": 0, "mismatch": False}},
])
def test_sparse_restore_matches_full_index(tmp_path,raw):
    pages=[Path(f"p{i}.png") for i in range(1000)] + [Path("p1.jpg")]
    p=tmp_path/"status.json"
    p.write_text(json.dumps({"pages":raw}),encoding="utf-8")
    def view():
        return NS(project=NS(images=pages), _word_fill_check_status={"old":{}},
                  _word_fill_mismatch_pages={99},_word_fill_status_path=lambda:p)
    old,new=view(),view()
    # An alternate dict retains the previous all-page lookup path.
    class AlternateDict(dict):
        pass
    legacy=NS(json=NS(loads=lambda _:{"pages":AlternateDict(raw)}))
    status._load_word_fill_status(old,legacy)
    status._load_word_fill_status(new,NS(json=json))
    assert old._word_fill_check_status==new._word_fill_check_status
    assert old._word_fill_mismatch_pages==new._word_fill_mismatch_pages
    if new._word_fill_check_status.get("p1",{}).get("mismatch"):
        assert len(pages)-1 in new._word_fill_mismatch_pages
        assert 1 not in new._word_fill_mismatch_pages


def test_empty_status_does_not_enumerate_pages(tmp_path):
    class Pages:
        def __iter__(self):
            pytest.fail("empty sidecar requires no page stem lookup")
    p=tmp_path/"status.json"
    p.write_text('{"pages":{}}',encoding="utf-8")
    view=NS(project=NS(images=Pages()),_word_fill_check_status={"old":{}},
            _word_fill_mismatch_pages={1},_word_fill_status_path=lambda:p)
    status._load_word_fill_status(view,NS(json=json))
    assert view._word_fill_check_status=={} and view._word_fill_mismatch_pages==set()


def test_missing_optional_status_uses_one_read_and_no_exists_probe(tmp_path, monkeypatch):
    p = tmp_path / "absent.json"
    view = NS(project=NS(images=[]), _word_fill_check_status={"old": {}},
              _word_fill_mismatch_pages={1}, _word_fill_status_path=lambda: p)
    monkeypatch.setattr(Path, "exists", lambda _: pytest.fail("read is the authoritative probe"))
    status._load_word_fill_status(view, NS(json=json))
    assert view._word_fill_check_status == {} and not view._word_fill_mismatch_pages


def test_empty_fill_status_does_not_extract_page_stem():
    class Page:
        @property
        def stem(self):
            pytest.fail("empty status should not extract any stem")
    view = NS(project=NS(images=[Page()]), _word_fill_check_status={})
    assert status._word_fill_status_text(view, None, 0) == "未核对"
    assert status._word_fill_status_text(view, None, 1) == "未核对"
