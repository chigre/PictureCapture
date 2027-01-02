"""Bounded PicDic DSL serialization preserves historical bytes."""
import zipfile

import pytest

from picture_capture.io.picdic import build_picdic_package, PicDicBuildCancelled
from picture_capture.persistence.project_storage import qt_root


@pytest.mark.parametrize("count", [1, 1019, 1020, 1021, 2048])
def test_picdic_dsl_chunk_boundaries_preserve_complete_bytes(tmp_path, count):
    pww = qt_root(tmp_path) / "PWW"
    pww.mkdir(parents=True)
    (pww / "a.png").write_bytes(b"first")
    (pww / "b.png").write_bytes(b"second")
    # A single repeated word deliberately spans more than one line chunk.
    word = "中國\\word"
    rows = [f"001|{i}|{word}|a.png" for i in range(count)]
    rows.append("001|9999|_上页末词条_|b.png")
    rows.append("001|10000|é|b.png")
    (pww / "001.PWWords").write_text("\n".join(rows), encoding="utf-8-sig")
    dsl, archive, words, images = build_picdic_package(tmp_path)
    assert (words, images) == (2, 2)
    expected = tmp_path / "expected.dsl"
    base = dsl.stem
    expected.write_text("\n".join([
        f'#NAME "{base}"', '#INDEX_LANGUAGE "English"',
        '#CONTENTS_LANGUAGE "English"', "",
        word.replace("\\", "\\\\"),
        *["    [s]a.png[/s]"] * count, "    [s]b.png[/s]", "",
        "é", "    [s]b.png[/s]", "",
    ]), encoding="utf-8-sig")
    assert dsl.read_bytes() == expected.read_bytes()
    with zipfile.ZipFile(archive) as zf:
        assert zf.namelist() == ["a.png", "b.png"]
        assert [zf.read(name) for name in zf.namelist()] == [b"first", b"second"]


@pytest.mark.parametrize("has_old", [False, True])
def test_cancel_during_dsl_generation_does_not_publish(tmp_path, has_old):
    pww = qt_root(tmp_path) / "PWW"
    pww.mkdir(parents=True)
    (pww / "a.png").write_bytes(b"crop")
    manifest = pww / "001.PWWords"
    manifest.write_text("001|1|old|a.png\n", encoding="utf-8")
    dsl, archive, _, _ = build_picdic_package(tmp_path)
    previous = dsl.read_bytes(), archive.read_bytes()
    if not has_old:
        dsl.unlink()
        archive.unlink()
    manifest.write_text("001|1|new|a.png\n001|2|next|a.png\n", encoding="utf-8")
    calls = 0

    def stop():
        nonlocal calls
        calls += 1
        # One manifest, two rows, prewrite, then the first lemma.
        return calls == 5

    with pytest.raises(PicDicBuildCancelled):
        build_picdic_package(tmp_path, should_stop=stop)
    if has_old:
        assert (dsl.read_bytes(), archive.read_bytes()) == previous
    else:
        assert not dsl.exists() and not archive.exists()
    assert not list(dsl.parent.glob(".*.tmp"))
    assert not list(dsl.parent.glob(".*.bak"))
