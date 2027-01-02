"""Page merge should switch images and its optional legacy manifest together."""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from PIL import Image
import pytest

from picture_capture.crop.single_line_merge_settings import merge_page_line_images
from picture_capture.models import ProjectState
from picture_capture.persistence.project_storage import qt_root


def _files(root, *, blank=False):
    page = root / "page.png"
    with Image.new("RGB", (20, 30), "white") as scan:
        scan.save(page)
    ProjectState.open(root)
    output = qt_root(root) / "PSW"
    strips = [output / f"page_SW_{index:03d}.png" for index in range(2)]
    merged = output / "page_SW_PAGE.png"
    manifest = output / "page.PSWords"
    for index, strip in enumerate(strips):
        with Image.new("RGB", (12, 5), "white" if blank else ["red", "blue"][index]) as line:
            line.save(strip)
    with Image.new("RGB", (8, 9), "green") as old:
        old.save(merged)
    manifest.write_text("".join(strip.name + "\n" for strip in strips), encoding="utf-8")
    return page, output, [SimpleNamespace(filename=p.name) for p in strips], strips, merged, manifest


def test_failed_legacy_manifest_publication_restores_old_page_and_rows(tmp_path, monkeypatch):
    page, output, records, strips, merged, manifest = _files(tmp_path)
    files = [*strips, merged, manifest]
    before = {path: path.read_bytes() for path in files}
    replace = os.replace

    def fail_new_manifest(source, target):
        if Path(target) == manifest and Path(source).suffix == ".tmp":
            raise PermissionError("injected manifest publish failure")
        return replace(source, target)

    monkeypatch.setattr(os, "replace", fail_new_manifest)
    with pytest.raises(PermissionError, match="injected manifest"):
        merge_page_line_images(page, records, output)

    assert {path: path.read_bytes() for path in files} == before


@pytest.mark.parametrize("blank", [False, True])
def test_process_exit_during_manifest_free_merge_recovers_on_open(tmp_path, blank):
    page, output, _, strips, merged, manifest = _files(tmp_path, blank=blank)
    files = [*strips, merged, manifest]
    before = {path: path.read_bytes() for path in files}
    child = subprocess.run([sys.executable, "-c", """
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from picture_capture.crop.single_line_merge_settings import merge_page_line_images

page, output = map(Path, sys.argv[1:3])
merged = output / "page_SW_PAGE.png"
first = output / "page_SW_000.png"
records = [SimpleNamespace(filename=f"page_SW_{i:03d}.png") for i in range(2)]
replace, unlink = os.replace, Path.unlink
blank = sys.argv[3] == "True"

def interrupt_replace(source, target):
    replace(source, target)
    if ((not blank and Path(target) == merged)
            or (blank and Path(source) == first)):
        os._exit(79)

def interrupt_unlink(path, *args, **kwargs):
    unlink(path, *args, **kwargs)
    if blank and path == first:
        os._exit(79)

os.replace = interrupt_replace
Path.unlink = interrupt_unlink
merge_page_line_images(page, records, output, write_manifest=False)
""", str(page), str(output), str(blank)], timeout=20)
    assert child.returncode == 79
    ProjectState.open(tmp_path)
    assert {path: path.read_bytes() for path in files} == before
    assert not list(output.glob(".*.bak"))
    assert not list(output.parent.glob("*/.crop-publish-*.json"))


@pytest.mark.parametrize("change", ["missing", "additional"])
def test_changed_row_set_is_not_merged_or_discarded(tmp_path, change):
    page, output, records, strips, merged, manifest = _files(tmp_path)
    if change == "missing":
        strips.pop().unlink()
    else:
        extra = output / "page_SW_002.png"
        extra.write_bytes(strips[0].read_bytes())
        strips.append(extra)
    files = [*strips, merged, manifest]
    before = {path: path.read_bytes() for path in files}
    with pytest.raises(OSError, match="切图"):
        merge_page_line_images(page, records, output)
    assert {path: path.read_bytes() for path in files} == before
