"""A literal scan stem must never match another page's stale crops."""
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture import processing_core as core
from picture_capture.models import AppSettings


@pytest.mark.parametrize("stem,foreign", [
    ("page[1]", "page1"), ("page[ab]", "pagea"), ("page[!x]", "pagey"),
    ("plain", "other"),
    ("scan_WW_appendix", "scan"),
])
@pytest.mark.parametrize("kind", ["whole", "illustration", "single", "single-no-manifest"])
def test_crop_reexport_removes_only_literal_page_stale_files(tmp_path, monkeypatch, stem, foreign, kind):
    page = tmp_path / f"{stem}.png"
    with Image.new("RGB", (40, 30), "white") as image:
        image.save(page)
    output = tmp_path / "out"
    output.mkdir()
    kinds = {"whole": ["WW"], "illustration": ["WW", "PIC"],
             "single": ["SW"], "single-no-manifest": ["SW"]}[kind]
    own = [output / f"{stem}_{k}_999.png" for k in kinds]
    # A different scan can itself contain a reserved crop delimiter. An
    # initial prefix match is not enough to establish ownership of its PNGs.
    other = [
        output / f"{other_stem}_{k}_999.png"
        for other_stem in (foreign, f"{stem}_{kinds[0]}_appendix")
        for k in kinds
    ]
    for path in own + other:
        with Image.new("RGB", (2, 3), "black") as image:
            image.save(path)
    previous = {path: path.read_bytes() for path in other}
    monkeypatch.setattr(core, "build_page_crop_plan",
                        lambda *_a, **_kw: core.PageCropPlan([], []))
    monkeypatch.setattr(core, "read_page_sections", lambda _: [])
    monkeypatch.setattr(core, "read_auxiliary_lines", lambda _: [])
    if kind == "whole":
        core.split_whole_entries(page, [], AppSettings(), output,
                                 integrate_illustrations=False)
    elif kind == "illustration":
        core.split_illustrations(page, [], output)
    else:
        monkeypatch.setattr(core, "_page_geometry_context",
                            lambda image, settings, index: (image, settings, None, object()))
        monkeypatch.setattr(core, "sort_entries_reading_order",
                            lambda entries, *_: list(entries))
        core.split_single_lines(page, [], AppSettings(), output,
                                page_sections=[], write_manifest=(kind == "single"))
    assert not any(path.exists() for path in own)
    assert {path: path.read_bytes() for path in other} == previous
