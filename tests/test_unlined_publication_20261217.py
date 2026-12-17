"""Unlined output cleanup never consumes another scan or publishes a partial set."""
import os
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw
import pytest

from picture_capture.crop.unlined_line_export import _save_unlined_rows, UnlinedRow
from picture_capture.models import ProjectState
from picture_capture.persistence.project_storage import qt_root


def _fixture(root):
    page = root / "p[1].png"
    with Image.new("RGB", (40, 48), "white") as img:
        draw = ImageDraw.Draw(img)
        draw.rectangle((7, 5, 22, 17), fill="black")
        draw.rectangle((11, 23, 30, 36), fill="navy")
        img.save(page)
    ProjectState.open(root)
    output = qt_root(root) / "PSW_UNLINED"
    output.mkdir()
    own = [output / f"p[1]_UL_{i:03d}.png" for i in range(2)]
    manifest = output / "p[1].UnlinedLines"
    # One distinct stem aliases an unescaped glob and the other contains a
    # reserved crop separator in the middle of its own legitimate basename.
    foreign = [output / "p1_UL_000.png", output / "p[1]_UL_extra_UL_001.png"]
    for index, path in enumerate([*own, *foreign]):
        with Image.new("RGB", (10+index, 6), "red") as crop:
            crop.save(path)
    manifest.write_bytes(b"legacy output list")
    return page, output, own, manifest, foreign


def _export(page, output, rows):
    with Image.open(page) as source:
        return _save_unlined_rows(
            source, page, rows, output, merge_by_page=False, filter_enabled=False,
            filter_blank=False, left_white_percent=50,
        )


def test_retiring_unlined_outputs_preserves_other_literal_stems(tmp_path):
    page, output, own, manifest, foreign = _fixture(tmp_path)
    expected = [f.read_bytes() for f in foreign]
    assert _export(page, output, []) == (0, 0, 0, False)
    assert all(not f.exists() for f in [*own, manifest])
    assert [f.read_bytes() for f in foreign] == expected


def test_failed_second_unlined_png_keeps_previous_set(tmp_path, monkeypatch):
    page, output, own, manifest, foreign = _fixture(tmp_path)
    expected = {f: f.read_bytes() for f in [*own, manifest, *foreign]}
    replace = os.replace

    def fail(src, dst):
        if Path(dst) == own[1] and Path(src).suffix == ".tmp":
            raise OSError("synthetic second PNG publication failure")
        return replace(src, dst)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="synthetic second"):
        _export(page, output, [
            UnlinedRow(0, 0, "body", (0, 0, 39, 21), 0),
            UnlinedRow(0, 1, "body", (0, 21, 39, 42), 0),
        ])
    assert {f: f.read_bytes() for f in expected} == expected


def test_process_exit_mid_unlined_png_publication_recovers_on_reopen(tmp_path):
    page, output, own, manifest, foreign = _fixture(tmp_path)
    expected = {f: f.read_bytes() for f in [*own, manifest, *foreign]}
    child = subprocess.run([sys.executable, "-c", """
import os
from pathlib import Path
import sys
from PIL import Image
from picture_capture.crop.unlined_line_export import _save_unlined_rows, UnlinedRow
page, output, first = map(Path, sys.argv[1:])
replace = os.replace
def interrupt(src, dst):
    replace(src, dst)
    if Path(dst) == first:
        os._exit(79)
os.replace = interrupt
with Image.open(page) as source:
    _save_unlined_rows(source, page, [
        UnlinedRow(0, 0, "body", (0, 0, 39, 21), 0),
        UnlinedRow(0, 1, "body", (0, 21, 39, 42), 0),
    ], output, merge_by_page=False, filter_enabled=False,
       filter_blank=False, left_white_percent=50)
""", str(page), str(output), str(own[0])], timeout=20)
    assert child.returncode == 79
    ProjectState.open(tmp_path)
    assert {f: f.read_bytes() for f in expected} == expected
    assert not list(output.glob(".*.bak"))
    assert not list(output.parent.glob("*/.crop-publish-*.json"))
