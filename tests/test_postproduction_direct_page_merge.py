"""The Postproduction worker publishes a complete page or leaves the old files."""
import os
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw
import pytest

from picture_capture.crop.single_line_merge_settings import merge_page_line_images
from picture_capture.crop.single_line_parallel import single_line_page_job
from picture_capture.io import formats
from picture_capture.models import AppSettings, Entry, ProjectState
from picture_capture.persistence.project_storage import qt_root
from picture_capture.processing import split_single_lines


def _scan(root, mode="RGB", *, blank=False):
    page = root / "scan[1]_SW_our.png"
    with Image.new(mode, (320, 400), "white" if mode == "RGB" else (0, 0, 0, 0)) as image:
        if not blank:
            draw = ImageDraw.Draw(image)
            values = ("black", "#252525", "#fafafa") if mode == "RGB" else (
                (64, 0, 9, 255), (0, 90, 30, 192), (0, 0, 0, 9),
            )
            for y, value in zip((93, 182, 271), values, strict=True):
                draw.rectangle((120, y, 172, y+18), fill=value)
        image.save(page)
    ProjectState.open(root)
    entries = [Entry(f"word{i:02d}", 105, y) for i, y in enumerate((93, 182, 271))]
    formats.write_pdic(formats.pdic_path(page), entries, 320, (page.name, "@", "@"))
    return page, qt_root(root) / "PSW"


@pytest.mark.parametrize("mode,blank", [("RGB", False), ("RGBA", False), ("RGB", True)])
def test_direct_merge_matches_legacy_bytes_and_records_without_staging_raw_rows(tmp_path, monkeypatch, mode, blank):
    from picture_capture.runtime import processing_core_runtime as runtime

    page, output = _scan(tmp_path, mode, blank=blank)
    scan_before = page.read_bytes()
    pdic_before = formats.pdic_path(page).read_bytes()
    old_serial = tmp_path / "reference"
    settings = AppSettings()
    old = split_single_lines(page, formats.read_pdic(formats.pdic_path(page)),
                             settings, old_serial, write_manifest=False)
    expected = merge_page_line_images(page, old, old_serial, write_manifest=False)
    assert (expected is not None) is not blank
    stale = output / f"{page.stem}_SW_999.png"
    stale.write_bytes(b"retired strip")
    other = output / f"{page.stem}_SW_neighbor_SW_999.png"
    other.write_bytes(b"other scan's strip")
    final = output / f"{page.stem}_SW_PAGE.png"
    final.write_bytes(b"old merged page")
    manifest = output / f"{page.stem}.PSWords"
    manifest.write_bytes(b"old manifest")

    def unexpected_raw_write(*args, **kwargs):
        raise AssertionError("a direct page merge must not stage a raw PNG")

    monkeypatch.setattr(runtime, "_stage_crop", unexpected_raw_write)
    _, _, records, merged = single_line_page_job(tmp_path, page, 0, settings, output, True)
    assert records == old and merged is (not blank)
    assert not stale.exists() and not manifest.exists()
    assert other.read_bytes() == b"other scan's strip"
    assert page.read_bytes() == scan_before and formats.pdic_path(page).read_bytes() == pdic_before
    if expected is not None:
        assert final.read_bytes() == expected.read_bytes()
    else:
        assert not final.exists()


@pytest.mark.parametrize("blank", [False, True])
def test_interrupted_direct_merge_recovers_previous_page_and_manifest(tmp_path, blank):
    page, output = _scan(tmp_path, blank=blank)
    stem = page.stem
    final = output / f"{stem}_SW_PAGE.png"
    strip = output / f"{stem}_SW_002.png"
    manifest = output / f"{stem}.PSWords"
    original = {final: b"old merged image", strip: b"old raw image", manifest: b"old manifest"}
    for path, data in original.items():
        path.write_bytes(data)
    child = subprocess.run([sys.executable, "-c", """
import os
from pathlib import Path
import sys
from picture_capture.crop.single_line_parallel import single_line_page_job
from picture_capture.models import AppSettings

root, page, out, final = map(Path, sys.argv[1:5])
blank = sys.argv[5] == "True"
replace = os.replace

def interrupt(source, target):
    replace(source, target)
    if ((not blank and Path(target) == final and Path(source).suffix == ".tmp")
            or (blank and Path(source) == final and Path(target).suffix == ".bak")):
        os._exit(79)

os.replace = interrupt
single_line_page_job(root, page, 0, AppSettings(), out, True)
""", os.fspath(tmp_path), os.fspath(page), os.fspath(output), os.fspath(final), str(blank)],
                           timeout=30)
    assert child.returncode == 79
    assert any(qt_root(tmp_path).glob("*/.crop-publish-*.pending.json"))
    assert ProjectState.open(tmp_path).images == [page]
    assert {path: path.read_bytes() for path in original} == original
    assert not list(output.glob(".*.bak"))
    assert not list(qt_root(tmp_path).glob("*/.crop-publish-*.json"))


def test_direct_merge_closes_full_page_buffers_before_allocating_canvas(tmp_path, monkeypatch):
    from picture_capture.crop import single_line_export
    from picture_capture.runtime import processing_core_runtime as runtime

    page, out = _scan(tmp_path)
    page_buffers = []
    original_context = runtime._page_geometry_context
    stage_merged = single_line_export._stage_merged_rows

    def track_page_buffers(image, *args):
        source, settings, analysis, geometry = original_context(image, *args)
        page_buffers.extend((image, source, analysis))
        return source, settings, analysis, geometry

    def check_before_stage(rows, target):
        assert page_buffers and rows
        for image in page_buffers:
            if isinstance(image, Image.Image):
                with pytest.raises(ValueError, match="closed image"):
                    image.getpixel((0, 0))
        return stage_merged(rows, target)

    monkeypatch.setattr(runtime, "_page_geometry_context", track_page_buffers)
    monkeypatch.setattr(single_line_export, "_stage_merged_rows", check_before_stage)
    assert single_line_page_job(tmp_path, page, 0, AppSettings(), out, True)[-1]
