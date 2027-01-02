"""Source-time SECTION witnesses use one strict geometry read per page."""
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.persistence.page_sections import PAGE_SECTIONS_FORMAT
from picture_capture.proofreading import review_risk_witness_storage as owner
from picture_capture.proofreading import review_section_provenance as geometry


def _fixture(root, monkeypatch, transform="identity", size=(240, 320), count=20):
    root = root.resolve()
    image, cache, pdic = root / "page.png", root / "page.json", root / "page.pdic"
    section = root / "section.json"
    with Image.new("RGB", size, "white") as scan:
        scan.save(image)
    layout = LayoutTransform(transform)
    cw, ch = layout.canonical_size(size)
    spans = [(10, ch // 2 - 10), (ch // 2 + 10, ch - 10)]
    section.write_text(json.dumps(dict(format=PAGE_SECTIONS_FORMAT, version=2,
        coordinate_space="source_image_pixels", source_width=size[0], source_height=size[1],
        layout_transform_internal=transform, sections=[dict(index=i,
            top_source_segment_xyxy=layout.canonical_segment_to_source((0, top), (cw-1, top), size),
            bottom_source_segment_xyxy=layout.canonical_segment_to_source((0, bottom), (cw-1, bottom), size))
            for i, (top, bottom) in enumerate(spans, 1)])), encoding="utf-8")
    points = [layout.canonical_to_source_point(20+i, spans[i % 2][0]+1, size) for i in range(count)]
    points.append(layout.canonical_to_source_point(20, ch//2, size))  # gap
    rows, saved = [], []
    for i, (x, y) in enumerate(points):
        word = f"word{i}"
        rows.append(dict(candidate_id=f"c{i}", source_x=x, source_y=y, word=word,
                         selected=True, coordinate_space="source_image_pixels", position_variant="refined"))
        saved.append(SimpleNamespace(x=x, y=y, word=word))
    cache.write_text(json.dumps(dict(review_candidates=rows)), encoding="utf-8")
    pdic.write_bytes(b"synthetic PDIC bytes")
    monkeypatch.setattr(owner, "ocr_cache_root", lambda project: root)
    monkeypatch.setattr(owner, "pdic_path_for_image", lambda page: pdic)
    monkeypatch.setattr(owner, "page_sections_read_path_for_image", lambda page: section)
    monkeypatch.setattr(owner, "read_pdic", lambda path: saved)
    monkeypatch.setattr(owner, "write_text_atomic", lambda path, text: path.write_text(text, encoding="utf-8"))
    args = dict(project_root=root, page=image, cache_path=cache, pdic_path=pdic)
    return args, (image, cache, pdic, section), points


@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
def test_batched_witness_matches_strict_single_point_geometry(tmp_path, monkeypatch, transform):
    args, paths, points = _fixture(tmp_path, monkeypatch, transform)
    expected = [geometry.section_key_for_source_point(paths[0], paths[3], x, y) for x, y in points]
    opened = []
    native = geometry.Image.open
    def open_image(*args, **kwargs):
        opened.append(True)
        return native(*args, **kwargs)
    monkeypatch.setattr(geometry.Image, "open", open_image)
    before = [p.read_bytes() for p in paths]
    assert owner.publish_review_risk_witnesses(**args) == 20
    assert opened == [True]
    record = json.loads(owner.review_risk_witness_path(paths[1]).read_text("utf-8"))
    assert record["witnesses"] == [dict(candidate_id=f"c{i}", source_x=x, source_y=y, section_key=sec)
        for i, ((x, y), sec) in enumerate(zip(points, expected)) if sec is not None]
    assert [p.read_bytes() for p in paths] == before


@pytest.mark.parametrize("fault", ["overlap", "no_eligible", "stale_during_geometry"])
def test_bad_geometry_or_source_drift_never_publishes(tmp_path, monkeypatch, fault):
    args, paths, points = _fixture(tmp_path, monkeypatch)
    section = paths[3]
    if fault == "overlap":
        data = json.loads(section.read_text("utf-8"))
        data["sections"][1]["top_source_segment_xyxy"] = [[0, 20], [239, 20]]
        section.write_text(json.dumps(data), encoding="utf-8")
    elif fault == "no_eligible":
        monkeypatch.setattr(owner, "read_pdic", lambda path: [])
        def forbidden(*args):
            pytest.fail("no eligible candidates must not decode SECTION")
        monkeypatch.setattr(owner, "section_keys_for_source_points", forbidden)
    else:
        native = owner.section_keys_for_source_points
        def mutate(*args):
            result = native(*args)
            section.write_bytes(section.read_bytes() + b" ")
            return result
        monkeypatch.setattr(owner, "section_keys_for_source_points", mutate)
    if fault == "stale_during_geometry":
        with pytest.raises(RuntimeError, match="source changed before"):
            owner.publish_review_risk_witnesses(**args)
    else:
        assert owner.publish_review_risk_witnesses(**args) == 0
    assert not owner.review_risk_witness_path(paths[1]).exists()


def test_sectionless_witness_never_decodes_geometry(tmp_path, monkeypatch):
    args, paths, points = _fixture(tmp_path, monkeypatch)
    paths[3].unlink()
    def forbidden(*args):
        pytest.fail("sectionless page must not decode SECTION")
    monkeypatch.setattr(owner, "section_keys_for_source_points", forbidden)
    assert owner.publish_review_risk_witnesses(**args) == len(points)
    record = json.loads(owner.review_risk_witness_path(paths[1]).read_text("utf-8"))
    assert all(row["section_key"] == "whole-page" for row in record["witnesses"])


@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
def test_unchanged_readback_preserves_exact_owner(tmp_path, monkeypatch, transform):
    args, paths, points = _fixture(tmp_path, monkeypatch, transform)
    assert owner.publish_review_risk_witnesses(**args) == 20
    origin = owner.review_risk_witness_path(paths[1])
    before = [p.read_bytes() for p in (*paths, origin)]
    result = owner.load_review_risk_witness(paths[1], "c0")
    assert result is not None
    assert (result.source_x, result.source_y) == points[0]
    assert result.section_key == "section-1"
    assert [p.read_bytes() for p in (*paths, origin)] == before


@pytest.mark.parametrize("changed", ["image", "section", "origin", "cache", "pdic"])
def test_change_during_geometry_rejects_witness(tmp_path, monkeypatch, changed):
    args, paths, _ = _fixture(tmp_path, monkeypatch)
    assert owner.publish_review_risk_witnesses(**args) == 20
    origin = owner.review_risk_witness_path(paths[1])
    path = dict(zip(("image", "cache", "pdic", "section", "origin"), (*paths, origin)))[changed]
    native = owner.section_key_for_source_point
    def mutate(*args):
        result = native(*args)
        if changed == "image":
            with Image.new("RGB", (240, 320), "black") as replacement:
                replacement.save(path)
        else:
            path.write_bytes(path.read_bytes() + b" ")
        return result
    monkeypatch.setattr(owner, "section_key_for_source_point", mutate)
    assert owner.load_review_risk_witness(paths[1], "c0") is None


def test_new_section_on_sectionless_page_rejects_witness(tmp_path, monkeypatch):
    args, paths, _ = _fixture(tmp_path, monkeypatch)
    section = paths[3]
    data = section.read_bytes()
    section.unlink()
    assert owner.publish_review_risk_witnesses(**args) == 21
    native = owner._snapshot
    def mutate(*args):
        result = native(*args)
        section.write_bytes(data)
        return result
    monkeypatch.setattr(owner, "_snapshot", mutate)
    assert owner.load_review_risk_witness(paths[1], "c0") is None


def test_sectionless_current_witness_still_loads(tmp_path, monkeypatch):
    args, paths, points = _fixture(tmp_path, monkeypatch)
    paths[3].unlink()
    assert owner.publish_review_risk_witnesses(**args) == 21
    result = owner.load_review_risk_witness(paths[1], "c0")
    assert result is not None and result.section_key == "whole-page"
    assert (result.source_x, result.source_y) == points[0]
