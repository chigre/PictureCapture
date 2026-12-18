"""Read-only PDIC count retains complete parser validation and injected readers."""
from types import SimpleNamespace

import pytest

from picture_capture.io import formats
from picture_capture.ui import page_index_workflow as index


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "gb18030"])
@pytest.mark.parametrize("text", ["", "\n  \r\n", "词条#1.5#-2.9\n字#0#3", "词#1#2#3#4#page#@#@\u2028字#2#3"])
def test_count_matches_full_reader(tmp_path, encoding, text):
    path = tmp_path / "page.PDIC"
    path.write_bytes(text.encode(encoding))
    assert formats.count_pdic_entries(path) == len(formats.read_pdic(path))


@pytest.mark.parametrize("bad", ["invalid", "bad#NaN#2", "bad#inf#2", "bad#2#invalid"])
def test_count_validates_later_rows_and_keeps_exception(tmp_path, bad):
    path = tmp_path / "page.PDIC"
    path.write_text("valid#1#2\n" + bad, encoding="utf-8")
    with pytest.raises((ValueError, OverflowError)) as original:
        formats.read_pdic(path)
    with pytest.raises(type(original.value)) as counted:
        formats.count_pdic_entries(path)
    assert str(counted.value) == str(original.value)


def test_count_does_not_construct_entries(tmp_path, monkeypatch):
    path = tmp_path / "page.PDIC"
    path.write_text("word#1#2\nword#3#4", encoding="utf-8")
    monkeypatch.setattr(formats, "Entry", lambda **kw: pytest.fail("count allocated Entry"))
    assert formats.count_pdic_entries(path) == 2
    assert formats.count_pdic_entries(tmp_path / "missing.PDIC") == 0


def test_page_metadata_uses_count_only_for_canonical_reader(tmp_path, monkeypatch):
    path = tmp_path / "page.PDIC"
    path.write_text("word#1#2\nword#3#4", encoding="utf-8")
    app = SimpleNamespace(project=SimpleNamespace(images=[path]), current_index=-1, current_page=None)
    deps = SimpleNamespace(read_pdic=formats.read_pdic, pdic_path=lambda p: p)
    monkeypatch.setattr(formats, "Entry", lambda **kw: pytest.fail("metadata allocated Entry"))
    assert index._page_metadata(app, deps, 0) == "2"
    deps.read_pdic = lambda _: [object()]
    assert index._page_metadata(app, deps, 0) == "1"


def test_application_page_metadata_needs_no_classification_sidecar(tmp_path, monkeypatch):
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io import gui_io
    from picture_capture.proofreading import classification

    module = build_application()
    path = tmp_path / "page.PDIC"
    path.write_text("詞#12#34\n𠯩#50#60", encoding="utf-8")
    app = SimpleNamespace(project=SimpleNamespace(images=[path]), current_index=-1, current_page=None)
    deps = SimpleNamespace(read_pdic=module.read_pdic, pdic_path=lambda p: p)
    assert deps.read_pdic is gui_io.read_pdic

    def forbid_sidecar(*args):
        pytest.fail("page count does not require classification metadata")

    monkeypatch.setattr(classification, "apply_classification_sidecar", forbid_sidecar)
    monkeypatch.setattr(formats, "Entry", lambda **kw: pytest.fail("metadata allocated Entry"))
    assert index._page_metadata(app, deps, 0) == "2"

    # The same parser validation applies to all rows, including after a valid
    # first marker, and the current page still uses its live editor entries.
    path.write_text("詞#12#34\ninvalid", encoding="utf-8")
    assert index._page_metadata(app, deps, 0) == "0"
    app.current_index, app.current_page, app.entries = 0, path, [object()] * 3
    assert index._page_metadata(app, deps, 0) == "3"


def test_invalid_classification_does_not_hide_valid_page_count(tmp_path):
    import json
    from picture_capture.bootstrap.application import build_application
    from picture_capture.proofreading.classification import (
        SIDECAR_FORMAT, classification_sidecar_path,
    )

    module = build_application()
    path = tmp_path / "page.PDIC"
    path.write_text("詞#12#34\n𠯩#50#60", encoding="utf-8")
    sidecar = classification_sidecar_path(path)
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text(json.dumps({"format": SIDECAR_FORMAT, "entries": [
        {"x": 12, "y": 34, "detected_head_height": "unreadable"}
    ]}), encoding="utf-8")
    before = path.read_bytes(), sidecar.read_bytes()
    with pytest.raises(ValueError):
        module.read_pdic(path)

    app = SimpleNamespace(project=SimpleNamespace(images=[path]), current_index=-1, current_page=None)
    deps = SimpleNamespace(read_pdic=module.read_pdic, pdic_path=lambda p: p)
    assert index._page_metadata(app, deps, 0) == "2"
    assert (path.read_bytes(), sidecar.read_bytes()) == before
