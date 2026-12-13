"""A missing eligible PWW image must never silently replace a complete PicDic."""
import zipfile

import pytest

from picture_capture.io.picdic import build_picdic_package, PicDicBuildCancelled
from picture_capture.persistence.project_storage import qt_root


@pytest.mark.parametrize("has_old", [False, True])
@pytest.mark.parametrize("kind", ["missing", "continuation", "unsafe", "all_missing", "stop", "valid", "case"])
def test_picdic_preserves_complete_product_when_manifest_image_is_unavailable(tmp_path, has_old, kind):
    pww = qt_root(tmp_path) / "PWW"
    pww.mkdir(parents=True)
    (pww / "a.png").write_bytes(b"first crop")
    (pww / "b.png").write_bytes(b"second crop")
    manifest = pww / "001.PWWords"
    manifest.write_text("001|1|old|a.png\n", encoding="utf-8")
    dsl, archive, _, _ = build_picdic_package(tmp_path)
    before = (dsl.read_bytes(), archive.read_bytes())
    if not has_old:
        dsl.unlink()
        archive.unlink()

    filename = {
        "missing": "missing.png", "continuation": "missing.png", "unsafe": "../a.png",
        "all_missing": "missing.png", "stop": "b.png", "valid": "b.png", "case": "B.PNG",
    }[kind]
    word = "_上页末词条_" if kind == "continuation" else "beta"
    prefix = "" if kind == "all_missing" else "001|1|alpha|a.png\n"
    manifest.write_text(prefix + f"001|2|{word}|{filename}\n", encoding="utf-8")
    sources = {p.name: p.read_bytes() for p in pww.iterdir()}
    if kind in {"valid", "case"}:
        result = build_picdic_package(tmp_path)
        assert result[2:] == (2, 2)
        with zipfile.ZipFile(result[1]) as zf:
            assert zf.namelist() == ["a.png", filename]
            assert zf.read(filename) == b"second crop"
    else:
        expected = PicDicBuildCancelled if kind == "stop" else RuntimeError
        with pytest.raises(expected) as exc:
            build_picdic_package(tmp_path, should_stop=lambda: kind == "stop")
        if kind not in {"stop", "all_missing"}:
            assert filename in str(exc.value)
            assert "图片引用无法解析" in str(exc.value)
        elif kind == "all_missing":
            assert "缺失图片" in str(exc.value)
        if has_old:
            assert (dsl.read_bytes(), archive.read_bytes()) == before
        else:
            assert not dsl.exists() and not archive.exists()
    assert {p.name: p.read_bytes() for p in pww.iterdir()} == sources
    assert not list(dsl.parent.glob(".*.tmp"))
    assert not list(dsl.parent.glob(".*.bak"))
