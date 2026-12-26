"""Damaged derived cache data must not be mistaken for a successful empty OCR."""
import json
import pytest

from picture_capture.ocr import page_detection as owner
from picture_capture.ocr.headword_models import OCRRecord


GOOD = {"text": "中文 café", "confidence": 0.93, "box": [1, 2, 3, 4]}


@pytest.mark.parametrize("bad", [
    None, 42, [], {}, {"column": 0, "ocr_records": []},
    {"ocr_records": None}, {"ocr_records": {}},
    {"ocr_records": [None]}, {"ocr_records": [{}]},
    *({"ocr_records": [dict(GOOD, box=box)]} for box in (
        None, [1, 2, 3], [1, 2, 3, 4, 5], "1234",
        [1, 2, 3, "bad"], [1, 2, 3, float("inf")],
    )),
    *({"ocr_records": [dict(GOOD, confidence=value)]} for value in (
        None, "bad", float("nan"), float("inf"),
    )),
    *({"ocr_records": [dict(GOOD, parent_box=value)]} for value in (
        {}, [1], ["bad", 2, 3, 4],
    )),
])
def test_bad_column_is_cache_miss_without_discarding_valid_neighbors(tmp_path, bad):
    path = tmp_path / "page.json"
    payload = {"signature": "sig", "columns": [
        {"column": 0, "ocr_records": [GOOD]}, bad,
        {"column": 2, "ocr_records": []},
    ]}
    path.write_text(json.dumps(payload), encoding="utf-8")
    columns = owner._load_cached_paddle_columns(path, "sig", False)
    assert owner._cached_paddle_records(columns, 0, OCRRecord) == [
        OCRRecord("中文 café", 0.93, (1, 2, 3, 4)),
    ]
    assert owner._cached_paddle_records(columns, 1, OCRRecord) is None
    assert owner._cached_paddle_records(columns, 2, OCRRecord) == []
    assert owner._cached_paddle_records(columns, 3, OCRRecord) is None


@pytest.mark.parametrize("payload", [
    None, 1, [], {}, {"signature": "other", "columns": []},
    {"signature": "sig", "columns": {}},
    {"signature": "sig", "columns": "text"},
])
def test_invalid_cache_root_or_signature_is_a_miss(tmp_path, payload):
    path = tmp_path / "page.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert owner._load_cached_paddle_columns(path, "sig", False) is None


def test_force_refresh_and_invalid_json(tmp_path):
    path = tmp_path / "page.json"
    assert owner._load_cached_paddle_columns(path, "sig", False) is None
    path.write_text("invalid JSON", encoding="utf-8")
    assert owner._load_cached_paddle_columns(path, "sig", False) is None
    path.write_text('{"signature":"sig","columns":[]}', encoding="utf-8")
    assert owner._load_cached_paddle_columns(path, "sig", True) is None
    assert owner._load_cached_paddle_columns(path, "sig", False) == []


def test_legacy_position_only_column_and_recovery_metadata():
    row = dict(GOOD, recovery="split", recovery_source_text="source",
               parent_box=[0, 0, 8, 9])
    assert owner._cached_paddle_records([{"ocr_records": [row]}], 0, OCRRecord) == [
        OCRRecord("中文 café", 0.93, (1, 2, 3, 4),
                  recovery="split", recovery_source_text="source",
                  parent_box=(0, 0, 8, 9)),
    ]
