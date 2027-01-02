"""A durable human original cannot be overwritten by a stale OCR selection."""
import json

import pytest

from picture_capture.io.formats import pdic_path, write_pdic
from picture_capture.models import Entry
from picture_capture.ocr.review_manual_selection import (
    guard_pdic_manual_replay, verify_pdic_manual_replay,
)


@pytest.fixture
def source(tmp_path):
    page = tmp_path / "001.png"
    cache = tmp_path / "001.json"
    manual = tmp_path / "001_manual_selection.json"
    cache.write_text(json.dumps({"review_candidates": [
        {"candidate_id": "c0", "source_x": 80, "source_y": 76, "word": "啁𠯩"}
    ]}), encoding="utf8")
    manual.write_text(json.dumps({"version": 1, "page": "001", "overrides": {
        "c0": {"selected": True, "word": "甲𠯩", "engine": "manual"}
    }}), encoding="utf8")
    return page, cache, manual


def persist(page, word, x=80, y=76):
    write_pdic(pdic_path(page), [Entry(word, x, y)], 640, ("001", "@", "@"))


def test_stale_manual_record_refuses_ocr_replay_without_modification(source):
    page, cache, manual = source
    persist(page, "人工𠯩")
    paths = (pdic_path(page), cache, manual)
    data = [p.read_bytes() for p in paths]
    with pytest.raises(RuntimeError, match="已保存PDIC"):
        guard_pdic_manual_replay(cache, page)
    assert [p.read_bytes() for p in paths] == data


def test_consistent_manual_record_replay_and_actual_source_race(source):
    page, cache, manual = source
    persist(page, "甲𠯩")
    receipt = guard_pdic_manual_replay(cache, page)
    assert receipt is not None
    verify_pdic_manual_replay(receipt)
    persist(page, "更新𠯩")
    with pytest.raises(RuntimeError, match="识别期间"):
        verify_pdic_manual_replay(receipt)


def test_unrelated_coordinate_is_not_inferred_as_conflict(source):
    page, cache, manual = source
    persist(page, "人工𠯩", x=81)
    verify_pdic_manual_replay(guard_pdic_manual_replay(cache, page))
    assert guard_pdic_manual_replay(None, page) is None


def test_manual_source_change_detected_after_initial_witness(source):
    page, cache, manual = source
    persist(page, "甲𠯩")
    receipt = guard_pdic_manual_replay(cache, page)
    manual.write_text("{}", encoding="utf8")
    with pytest.raises(RuntimeError, match="识别期间"):
        verify_pdic_manual_replay(receipt)


def test_real_current_worker_refuses_stale_replay_before_inference(source):
    from PIL import Image
    from picture_capture.detection.current_page_worker import detect_current_page
    from picture_capture.models import AppSettings

    page, cache, manual = source
    with Image.new("RGB", (640, 460), "white") as image:
        image.save(page)
    persist(page, "人工𠯩")
    paths = (page, pdic_path(page), cache, manual)
    before = [p.read_bytes() for p in paths]
    def forbidden(*args, **kwargs):
        pytest.fail("stale human text reached OCR inference")
    with pytest.raises(RuntimeError, match="已保存PDIC"):
        detect_current_page(page, page.parent, AppSettings(detection_method="paddleocr"),
                            page_index=0, page_sections=[], cache_path=cache, filter_path=None,
                            force_paddle_refresh=True, deps={"Image": Image, "normalize_page_rgb": lambda x: x.copy(),
                                                              "detect_entries": forbidden})
    assert [p.read_bytes() for p in paths] == before
