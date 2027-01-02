"""Training v2 annotation is derived from the artifacts included in the package."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture import training_export as facade
from picture_capture.models import AppSettings


@pytest.mark.parametrize("when", ["before", "after"])
def test_v2_annotation_reads_the_copied_snapshot(tmp_path, monkeypatch, when):
    project = tmp_path / "project"
    project.mkdir()
    page = project / "001.png"
    with Image.new("RGB", (20, 30), "white") as im:
        im.save(page)
    pdic, ppp = project / "001.pdic", project / "001.ppp"
    pdic.write_text("alpha#2#3#10#10#001#@#@\n", encoding="utf-8")
    ppp.write_text("1\tfigure\t1,2|3,4\n", encoding="utf-8")
    ocr = project / "ocr"
    ocr.mkdir()
    cache, manual = ocr / "001.json", ocr / "001_manual_selection.json"
    cache.write_text('{"review_candidates":[{"id":"old"}]}', encoding="utf-8")
    manual.write_text('{"manual":true}', encoding="utf-8")
    monkeypatch.setattr(facade, "pdic_path", lambda _: pdic)
    monkeypatch.setattr(facade, "ppp_read_path_for_image", lambda _: ppp)
    monkeypatch.setattr(facade, "ocr_cache_root", lambda _: ocr)
    geom = SimpleNamespace(column_starts=[0], column_paths=[],
        transform=SimpleNamespace(kind="identity", canonical_size=lambda size: size))
    monkeypatch.setattr(facade, "derive_geometry", lambda *_: geom)
    monkeypatch.setattr(facade, "effective_page_settings", lambda *_:
                        SimpleNamespace(character_height=8, row_padding=1))
    monkeypatch.setattr(facade, "page_template_analysis_image", lambda im, *_: im)
    monkeypatch.setattr(facade, "column_index", lambda *_: 0)
    monkeypatch.setattr(facade, "_candidate_ground_truth_link", lambda *_: {})
    monkeypatch.setattr(facade, "excluded_source_side", lambda *_: None)
    real_copy = facade.shutil.copy2

    def mutate(source):
        if source == page:
            with Image.new("RGB", (31, 43), "red") as im:
                im.save(source)
        elif source == pdic:
            pdic.write_text("beta#8#9#10#10#001#@#@\n", encoding="utf-8")
        elif source == ppp:
            ppp.write_text("1\tother\t7,8|9,10\n", encoding="utf-8")
        elif source == cache:
            cache.write_text('{"review_candidates":[{"id":"new"}]}', encoding="utf-8")
        elif source == manual:
            manual.write_text('{"manual":false}', encoding="utf-8")

    def copy(source, target, *args, **kwargs):
        source = Path(source)
        if when == "before":
            mutate(source)
        result = real_copy(source, target, *args, **kwargs)
        if when == "after":
            mutate(source)
        return result

    monkeypatch.setattr(facade.shutil, "copy2", copy)
    stage = tmp_path / "stage"
    record = facade.export_training_page(page, project, AppSettings(), stage, 0)
    data = json.loads((stage / record["annotation"]).read_text(encoding="utf-8"))
    with Image.open(stage / record["image"]) as included:
        assert included.size == (data["image"]["width"], data["image"]["height"])
        assert included.size == ((31, 43) if when == "before" else (20, 30))
    truth = facade.read_pdic(stage / data["artifacts"]["pdic"])[0]
    assert (truth.word, truth.x, truth.y) == (
        data["ground_truth_lines"][0]["word"],
        data["ground_truth_lines"][0]["source_x"],
        data["ground_truth_lines"][0]["source_y"],
    )
    region = facade.read_ppp(stage / data["artifacts"]["ppp"])[0]
    assert region.label == data["illustration_polygons"][0]["label"]
    assert [list(p) for p in region.points] == data["illustration_polygons"][0]["source_points_xy"]
    assert data["ocr_trace"]["candidates"] == json.loads(
        (stage / "ocr/001.json").read_text(encoding="utf-8"))["review_candidates"]
    assert data["ocr_trace"]["manual_selection"] == json.loads(
        (stage / "ocr/001_manual_selection.json").read_text(encoding="utf-8"))

@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("failure", ["none", "settings", "mask", "geometry"])
def test_v2_releases_private_pixels_before_sidecar_reads_and_on_failure(
    tmp_path, monkeypatch, alias, failure,
):
    page = tmp_path / "001.png"
    with Image.new("RGBA", (64, 80), (20, 40, 60, 100)) as im:
        im.save(page)
    pdic = tmp_path / "001.pdic"
    pdic.write_text("alpha#2#3#10#10#001#@#@\n", encoding="utf-8")
    owned = []
    normalize = facade.normalize_page_rgb

    def captured(opened):
        image = normalize(opened)
        owned.append(image)
        return image

    def effective(*args):
        if failure == "settings":
            raise RuntimeError("settings")
        return SimpleNamespace(character_height=8, row_padding=1)

    def mask(image, *_):
        if failure == "mask":
            raise RuntimeError("mask")
        if alias:
            return image
        analysis = image.copy()
        owned.append(analysis)
        return analysis

    def geometry(image, *_):
        assert image.size == (64, 80)
        assert image.mode == "RGB"
        if failure == "geometry":
            raise RuntimeError("geometry")
        return SimpleNamespace(column_starts=[0], column_paths=[],
            transform=SimpleNamespace(kind="identity", canonical_size=lambda size: size))

    def assert_released():
        assert owned
        for image in owned:
            with pytest.raises(ValueError):
                image.getpixel((0, 0))

    def pdic_path_after_geometry(_):
        assert_released()
        return pdic

    monkeypatch.setattr(facade, "normalize_page_rgb", captured)
    monkeypatch.setattr(facade, "effective_page_settings", effective)
    monkeypatch.setattr(facade, "page_template_analysis_image", mask)
    monkeypatch.setattr(facade, "derive_geometry", geometry)
    monkeypatch.setattr(facade, "pdic_path", pdic_path_after_geometry)
    monkeypatch.setattr(facade, "ppp_read_path_for_image", lambda _: tmp_path / "missing.ppp")
    monkeypatch.setattr(facade, "ocr_cache_root", lambda _: tmp_path / "missing_ocr")
    monkeypatch.setattr(facade, "column_index", lambda *_: 0)
    monkeypatch.setattr(facade, "excluded_source_side", lambda *_: None)
    stage = tmp_path / "stage"
    if failure != "none":
        with pytest.raises(RuntimeError, match=failure):
            facade.export_training_page(page, tmp_path, AppSettings(), stage, 0)
    else:
        record = facade.export_training_page(page, tmp_path, AppSettings(), stage, 0)
        data = json.loads((stage / record["annotation"]).read_text(encoding="utf-8"))
        assert (data["image"]["width"], data["image"]["height"]) == (64, 80)
        assert data["ground_truth_lines"][0]["word"] == "alpha"
    assert_released()
