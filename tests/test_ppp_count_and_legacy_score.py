"""Metadata-only PPP counting and legacy text scoring preserve reader semantics."""
from random import Random
from types import SimpleNamespace
import pytest
from picture_capture.io import formats, gui_io
from picture_capture.text import encoding
from picture_capture.ui import page_index_workflow as index


@pytest.mark.parametrize("codec", ["utf-8", "utf-8-sig", "utf-16", "utf-32", "gb18030", "big5"])
@pytest.mark.parametrize("text", [
    "",
    " \n\r\ninvalid\n",
    "1\t圖\t|1,2|3.5,-4.9|skip|\n2\t字\t\n",
    "1\t圖\t|1e2,2e-1| 3 , -4 \tignored\n2\t字\t|0,0",
])
def test_count_matches_reader_for_legacy_encodings(tmp_path, codec, text):
    path = tmp_path / "page.PPP"
    path.write_bytes(text.encode(codec))
    assert formats.count_ppp_regions(path) == len(formats.read_ppp(path))


@pytest.mark.parametrize("token", ["bad,1", "1,bad", "NaN,0", "0,inf", "1,2,3", "1e309,0"])
def test_count_validates_late_invalid_coordinate(tmp_path, token):
    path = tmp_path / "page.PPP"
    path.write_text("1\t啁𠯩\t|10,20\n2\t圖\t|"+token, encoding="utf-8")
    with pytest.raises((ValueError, OverflowError)) as old:
        formats.read_ppp(path)
    with pytest.raises(type(old.value)) as new:
        formats.count_ppp_regions(path)
    assert str(new.value) == str(old.value)


def test_native_metadata_count_does_not_allocate_polygons(tmp_path, monkeypatch):
    path = tmp_path / "page.PPP"
    path.write_text("1\t啁𠯩\t|10,20\n2\t圖\t|30,40", encoding="utf-8")
    app = SimpleNamespace(project=SimpleNamespace(images=[path]), current_index=-1,
                          current_page=None, _ppp_read_path=lambda page: page)
    deps = SimpleNamespace(read_ppp=gui_io.read_ppp)
    monkeypatch.setattr(formats, "PolygonRegion", lambda **kw: pytest.fail("count allocated polygon"))
    assert index._page_illustration_count_text(app, deps, 0) == "2"
    assert formats.count_ppp_regions(tmp_path / "absent.PPP") == 0
    deps.read_ppp = lambda _: [object()]
    assert index._page_illustration_count_text(app, deps, 0) == "1"
    app.current_index, app.current_page, app.polygons = 0, path, [object()] * 3
    deps.read_ppp = lambda _: pytest.fail("current page must use live polygons")
    assert index._page_illustration_count_text(app, deps, 0) == "3"


def test_metadata_count_retains_blank_and_invalid_semantics(tmp_path):
    path = tmp_path / "page.PPP"
    app = SimpleNamespace(project=SimpleNamespace(images=[path]), current_index=-1,
                          current_page=None, _ppp_read_path=lambda page: page)
    deps = SimpleNamespace(read_ppp=formats.read_ppp)
    assert index._page_illustration_count_text(app, deps, 0) == ""
    path.write_text("1\t圖\t|bad,2", encoding="utf-8")
    assert index._page_illustration_count_text(app, deps, 0) == ""
    path.write_text("1\t圖\t|inf,2", encoding="utf-8")
    with pytest.raises(OverflowError):
        index._page_illustration_count_text(app, deps, 0)


def historical_score(text):
    common = sum(char in encoding._COMMON_CJK for char in text)
    cjk = sum("\u3400" <= char <= "\u9fff" for char in text)
    hangul = sum("\uac00" <= char <= "\ud7af" for char in text)
    return common * 5 + cjk - hangul * 8


def test_legacy_score_matches_all_unicode_blocks():
    for start in range(0, 0x110000, 1024):
        text = "".join(chr(i) for i in range(start, min(start+1024, 0x110000)))
        assert encoding._cjk_likelihood(text) == historical_score(text)
    rng = Random(541)
    for _ in range(100):
        text = "".join(rng.choices("中文詞條𠯩한국日本語ABC\x00\n", k=rng.randrange(1000)))
        assert encoding._cjk_likelihood(text) == historical_score(text)


@pytest.mark.parametrize("codec,text", [
    ("gb18030", "詞條 中文 測試 啁𠯩\n"*50),
    ("big5", "詞條 中文 測試\n"*50),
    ("utf-8", "詞條𠯩\n"),
    ("utf-16", "漢字中文\n"),
])
def test_encoding_selection_retains_historical_result(tmp_path, monkeypatch, codec, text):
    data = text.encode(codec)
    path = tmp_path / "wordslist.txt"
    path.write_bytes(data)
    actual = encoding.decode_text_bytes(data), encoding.detect_text_file_encoding(path)
    monkeypatch.setattr(encoding, "_cjk_likelihood", historical_score)
    assert actual == (encoding.decode_text_bytes(data), encoding.detect_text_file_encoding(path))
