"""Independent staging for optional fill status and safe SECTION parsing."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from picture_capture.persistence import page_sections as sections
from picture_capture.ui import word_fill_status_workflow as status


def _view(path, index):
    return SimpleNamespace(
        _word_fill_status_path=lambda: path,
        _word_fill_check_status={str(index): {"state": "match"}},
    )


def test_fill_status_concurrent_writers_have_private_staging(tmp_path, monkeypatch):
    path = tmp_path / "status.json"
    original = os.replace
    barrier = threading.Barrier(2)
    publication_lock = threading.Lock()
    sources = []

    def replace(source, destination):
        sources.append(source)
        barrier.wait(timeout=5)
        # Test unique staging independently of Windows replacement contention.
        with publication_lock:
            original(source, destination)

    monkeypatch.setattr(os, "replace", replace)
    deps = SimpleNamespace(json=json, os=os)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(status._persist_word_fill_status, _view(path, i), deps)
                   for i in range(2)]
        for future in futures:
            future.result(timeout=10)
    assert len(set(sources)) == 2
    assert json.loads(path.read_text(encoding="utf-8")) in [
        {"version": 2, "pages": {str(i): {"state": "match"}}} for i in range(2)
    ]
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("fault", ["dump", "replace"])
def test_fill_status_failure_preserves_prior_and_foreign_temp(tmp_path, monkeypatch, fault):
    path = tmp_path / "status.json"
    path.write_bytes(b"previous")
    foreign = tmp_path / ".status.json.tmp"
    foreign.write_bytes(b"other writer")

    def fail(*args, **kwargs):
        raise OSError("injected")

    monkeypatch.setattr(json if fault == "dump" else os, fault, fail)
    with pytest.raises(OSError, match="injected"):
        status._persist_word_fill_status(_view(path, 1), SimpleNamespace(json=json, os=os))
    assert path.read_bytes() == b"previous"
    assert foreign.read_bytes() == b"other writer"
    assert list(tmp_path.glob("*.tmp")) == [foreign]


@pytest.mark.parametrize("rows", [[], None, {}, "bad"])
def test_empty_section_records_never_open_scan(tmp_path, monkeypatch, rows):
    page = tmp_path / "page.png"
    sidecar = sections.page_sections_path_for_image(page)
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text(json.dumps({
        "coordinate_space": sections.SOURCE_COORDINATE_SPACE, "sections": rows,
    }), encoding="utf-8")
    opened = []

    def unexpected(*args, **kwargs):
        opened.append(args)
        raise OSError("image unavailable")

    monkeypatch.setattr(sections.Image, "open", unexpected)
    assert sections.read_page_sections(page) == []
    assert opened == []


@pytest.mark.parametrize("point", [
    [float("inf"), 0], [0, float("-inf")], [float("nan"), 1],
    [None, 0], ["x", 0],
])
def test_nonfinite_or_invalid_section_point_is_ignored(point):
    assert sections._point(point) is None


def test_valid_section_point_keeps_integer_conversion():
    assert sections._point(["4", 5]) == (4, 5)


@pytest.mark.parametrize("invalid", [float("inf"), float("-inf"), float("nan"), None, "bad"])
@pytest.mark.parametrize("field", ["line_count", "word_count"])
def test_invalid_fill_count_does_not_erase_other_pages(tmp_path, invalid, field):
    path = tmp_path / "status.json"
    path.write_text(json.dumps({"version": 2, "pages": {
        "first": {"line_count": 3, "word_count": 2, "state": "mismatch"},
        "bad": {"line_count": 3, "word_count": 3, field: invalid},
        "last": {"line_count": 4, "word_count": 4, "state": "match"},
    }}), encoding="utf-8")
    view = SimpleNamespace(
        project=SimpleNamespace(images=[tmp_path / (name + ".png") for name in ("first", "bad", "last")]),
        _word_fill_status_path=lambda: path, _word_fill_mismatch_pages=set(),
    )
    deps = SimpleNamespace(json=json, os=os)
    status._load_word_fill_status(view, deps)
    assert set(view._word_fill_check_status) == {"first", "last"}
    assert view._word_fill_mismatch_pages == {0}
    assert [status._word_fill_status_text(view, deps, i) for i in range(3)] == ["多 1", "未核对", "一致"]
    status._persist_word_fill_status(view, deps)
    status._load_word_fill_status(view, deps)
    assert set(view._word_fill_check_status) == {"first", "last"}
    assert view._word_fill_mismatch_pages == {0}
