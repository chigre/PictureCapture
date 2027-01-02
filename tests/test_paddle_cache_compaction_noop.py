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


def test_cache_changed_during_compaction_preserves_newer_result(tmp_path):
    path = tmp_path / "page.json"
    path.write_text('{"columns":[]}', encoding="utf-8")
    sidecar = tmp_path / "diagnostics.txt"
    sidecar.write_text("keep", encoding="utf-8")
    newer = '{"columns":[{"ocr_records":[{"text":"new"}]}]}'

    def changed(payload):
        path.write_text(newer, encoding="utf-8")
        return _compact(payload)

    with pytest.raises(OSError, match="changed during compaction"):
        storage.compact_ocr_cache_file_impl(
            path, sidecar_paths=lambda _: [sidecar], compact_payload=changed,
            write_json=lambda *args: pytest.fail("stale data must not publish"),
        )
    assert path.read_text(encoding="utf-8") == newer
    assert sidecar.read_text(encoding="utf-8") == "keep"


def test_new_diagnostics_during_publication_are_not_deleted(tmp_path):
    path = tmp_path / "page.json"
    path.write_text('{"columns":[]}', encoding="utf-8")
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("old a", encoding="utf-8")
    b.write_text("old b", encoding="utf-8")

    def writer(target, payload):
        _writer(target, payload)
        b.write_text("new diagnostic output", encoding="utf-8")

    with pytest.raises(OSError, match="changed during compaction"):
        _run(path, [a, b], writer)
    assert a.read_text(encoding="utf-8") == "old a"
    assert b.read_text(encoding="utf-8") == "new diagnostic output"


def test_nonregular_diagnostic_rejected_before_publication(tmp_path):
    path = tmp_path / "page.json"
    path.write_text('{"columns":[]}', encoding="utf-8")
    sidecar = tmp_path / "diagnostics.txt"
    sidecar.mkdir()
    with pytest.raises(ValueError, match="regular OCR cache"):
        _run(path, [sidecar], lambda *args: pytest.fail("invalid role"))
    assert sidecar.is_dir()
    assert path.read_text(encoding="utf-8") == '{"columns":[]}'


def test_cache_cannot_be_its_own_diagnostic(tmp_path):
    path = tmp_path / "page.json"
    path.write_text('{"columns":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="Overlapping"):
        _run(path, [path])
    assert path.read_text(encoding="utf-8") == '{"columns":[]}'


def test_duplicate_diagnostics_counted_only_once(tmp_path):
    path = tmp_path / "page.json"
    raw = _encode(_compact({"columns": []}))
    path.write_text(raw, encoding="utf-8")
    sidecar = tmp_path / "diagnostics.txt"
    sidecar.write_bytes(b"debug")
    assert _run(path, [sidecar, sidecar]) == (len(raw.encode()) + 5, len(raw.encode()), 1)


def test_unverified_cache_publication_preserves_diagnostics(tmp_path):
    path = tmp_path / "page.json"
    path.write_text('{"columns":[]}', encoding="utf-8")
    sidecar = tmp_path / "diagnostics.txt"
    sidecar.write_bytes(b"debug")
    with pytest.raises(OSError, match="publication could not be verified"):
        _run(path, [sidecar], lambda *_: None)
    assert sidecar.read_bytes() == b"debug"


def test_compaction_accepts_equivalent_json_from_custom_writer(tmp_path):
    path = tmp_path / "page.json"
    path.write_text('{"columns":[]}', encoding="utf-8")
    sidecar = tmp_path / "diagnostics.txt"
    sidecar.write_bytes(b"debug")

    def pretty_writer(target, payload):
        target.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    assert _run(path, [sidecar], pretty_writer)[2] == 1
    assert json.loads(path.read_text(encoding="utf-8")) == _compact({"columns": []})
    assert not sidecar.exists()


def test_compaction_rejects_semantically_different_custom_write(tmp_path):
    path = tmp_path / "page.json"
    path.write_text('{"columns":[]}', encoding="utf-8")
    sidecar = tmp_path / "diagnostics.txt"
    sidecar.write_bytes(b"keep")

    def incorrect_writer(target, payload):
        target.write_text(json.dumps(dict(payload, columns=[{"column": 99}])), encoding="utf-8")

    with pytest.raises(OSError, match="publication could not be verified"):
        _run(path, [sidecar], incorrect_writer)
    assert sidecar.read_bytes() == b"keep"
