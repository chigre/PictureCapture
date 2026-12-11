"""Regression tests for idempotent machine-owned OCR cache compaction."""
import json
import pytest

from picture_capture.ocr import paddle_cache_storage as storage


def _compact(payload):
    return storage.compact_ocr_cache_payload_impl(
        payload, source_only=lambda value: value,
        compact_candidate=lambda row: storage.compact_cached_candidate_impl(
            row, source_only=lambda value: value),
    )


def _encode(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _writer(path, payload):
    storage.atomic_write_json_impl(path, payload, write_text=storage.atomic_write_text_impl)


def _run(path, sidecars=(), writer=_writer):
    return storage.compact_ocr_cache_file_impl(
        path, sidecar_paths=lambda _: list(sidecars), compact_payload=_compact, write_json=writer,
    )


def test_identical_compact_cache_skips_writer_but_removes_sidecars(tmp_path):
    path = tmp_path / "page.json"
    raw = _encode(_compact({"columns": [{"column": 0, "ocr_records": [{"text": "漢字"}]}]}))
    path.write_text(raw, encoding="utf-8")
    before = path.stat()
    sidecar = tmp_path / "diagnostics.txt"
    sidecar.write_bytes(b"debug")
    def forbidden(*args):
        pytest.fail("identical cache should not be rewritten")
    assert _run(path, [sidecar], forbidden) == (before.st_size + 5, before.st_size, 1)
    assert path.read_bytes() == raw.encode("utf-8")
    assert path.stat().st_mtime_ns == before.st_mtime_ns
    assert not sidecar.exists()


@pytest.mark.parametrize("raw", [
    '{"columns":[]}',
    '{"columns": [], "cache_storage": "compact-v1"}',
    '{"columns":[{"column":0,"debug":true}],"cache_storage":"compact-v1"}',
    '{"columns":[{"candidates":[{"box":[1,2,3,4],"debug":true}]}],"cache_storage":"compact-v1"}',
])
def test_noncanonical_cache_is_rewritten_even_with_marker(tmp_path, raw):
    path = tmp_path / "page.json"
    path.write_text(raw, encoding="utf-8")
    seen = []
    def writer(target, payload):
        seen.append(payload)
        _writer(target, payload)
    _run(path, writer=writer)
    assert seen == [_compact(json.loads(raw))]
    assert path.read_bytes() == _encode(seen[0]).encode("utf-8")


def test_bad_cache_does_not_delete_sidecar(tmp_path):
    path = tmp_path / "page.json"
    path.write_text("[]", encoding="utf-8")
    sidecar = tmp_path / "diagnostics.txt"
    sidecar.write_text("debug", encoding="utf-8")
    with pytest.raises(ValueError):
        _run(path, [sidecar])
    assert sidecar.exists()
    assert path.read_text(encoding="utf-8") == "[]"
