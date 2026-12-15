from __future__ import annotations

"""Implementation helpers for compact Paddle OCR cache persistence.

Historical public/core names remain defined in paddle_headwords_core.
Dependencies that participate in the public monkeypatch contract are supplied
explicitly by those core wrappers at call time.
"""

import json
import os
import stat
from pathlib import Path
import tempfile
from typing import Any, Callable


def atomic_write_text_impl(
    path: Path,
    text: str,
    *,
    encoding: str = "utf-8",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding=encoding,
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except BaseException:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                # Cleanup must not replace the original write failure.
                pass
        raise


def _compact_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def atomic_write_json_impl(
    path: Path,
    payload: dict[str, Any],
    *,
    write_text: Callable[..., None],
) -> None:
    write_text(
        path,
        _compact_json(payload),
        encoding="utf-8",
    )


def compact_cached_candidate_impl(
    row: Any,
    *,
    source_only: Callable[[Any], Any],
) -> Any:
    if not isinstance(row, dict):
        return row
    if "meta" in row:
        return {"meta": source_only(row.get("meta") or {})}
    compact: dict[str, Any] = {}
    for key in ("box", "accepted", "reject_reason"):
        if key in row:
            compact[key] = source_only(row[key])
    features = row.get("features")
    if isinstance(features, dict):
        kept_features = {
            key: features[key]
            for key in (
                "visual_marker_template_score",
                "ordinary_strong_edge_visual_rescue",
            )
            if key in features
        }
        if kept_features:
            compact["features"] = kept_features
    return compact


def compact_ocr_cache_payload_impl(
    payload: dict[str, Any],
    *,
    source_only: Callable[[Any], Any],
    compact_candidate: Callable[[Any], Any],
) -> dict[str, Any]:
    result = dict(payload)
    compact_columns: list[dict[str, Any]] = []
    for raw in list(payload.get("columns") or []):
        if not isinstance(raw, dict):
            continue
        column: dict[str, Any] = {}
        for key in ("column", "band_size", "ocr_records", "paddle_accepted_count"):
            if key in raw:
                column[key] = source_only(raw[key])
        candidates = [
            compact_candidate(item)
            for item in list(raw.get("candidates") or [])
        ]
        if candidates:
            column["candidates"] = candidates
        compact_columns.append(column)
    result["columns"] = compact_columns
    result["cache_storage"] = "compact-v1"
    return source_only(result)


def regenerable_sidecars_impl(
    cache_path: Path,
    *,
    suffixes: tuple[str, ...],
) -> list[Path]:
    return [
        cache_path.with_name(f"{cache_path.stem}{suffix}")
        for suffix in suffixes
    ]


def _cache_file_stamp(path: Path):
    """Observe regular files only; missing paths are legitimate."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Not a regular OCR cache file: {path.name}")
    return (info.st_dev, info.st_ino, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _require_unchanged(path: Path, stamp) -> None:
    if _cache_file_stamp(path) != stamp:
        raise OSError(f"OCR cache changed during compaction: {path.name}")


def compact_ocr_cache_file_impl(
    cache_path: Path,
    *,
    sidecar_paths: Callable[[Path], list[Path]],
    compact_payload: Callable[[dict[str, Any]], dict[str, Any]],
    write_json: Callable[[Path, dict[str, Any]], None],
) -> tuple[int, int, int]:
    cache_path = Path(cache_path)
    sidecars = list(dict.fromkeys(Path(path) for path in sidecar_paths(cache_path)))
    roles = [cache_path, *sidecars]
    if len({path.resolve() for path in roles}) != len(roles):
        raise ValueError("Overlapping OCR cache and diagnostic paths")
    # Observe all inputs before any write or deletion. This is an optimistic
    # freshness guard, not a lock against an uncooperative external writer.
    stamps = {path: _cache_file_stamp(path) for path in roles}
    before_bytes = sum(stamp[2] for stamp in stamps.values() if stamp is not None)
    cache_stamp = stamps[cache_path]

    if cache_stamp is not None:
        raw_text = cache_path.read_text(encoding="utf-8")
        payload = json.loads(raw_text)
        if not isinstance(payload, dict):
            raise ValueError(f"OCR cache is not a JSON object: {cache_path.name}")
        compacted = compact_payload(payload)
        for path, stamp in stamps.items():
            _require_unchanged(path, stamp)
        # Validate compact-v1 contents; skip a write only for canonical bytes.
        expected = _compact_json(compacted)
        if payload.get("cache_storage") != "compact-v1" or raw_text != expected:
            write_json(cache_path, compacted)
            cache_stamp = _cache_file_stamp(cache_path)
            if cache_stamp is None:
                raise OSError("OCR cache publication could not be verified")
            published = cache_path.read_text(encoding="utf-8")
            if published != expected:
                # Custom historical writer hooks may preserve identical JSON
                # data with different whitespace or object member ordering.
                # Canonical production writes take the cheaper byte fast path.
                try:
                    matches = (json.dumps(json.loads(published), sort_keys=True)
                               == json.dumps(json.loads(expected), sort_keys=True))
                except (ValueError, TypeError):
                    matches = False
                if not matches:
                    raise OSError("OCR cache publication could not be verified")

    # Do not remove diagnostics if a source changed while compacting.
    _require_unchanged(cache_path, cache_stamp)
    for path in sidecars:
        _require_unchanged(path, stamps[path])
    removed = 0
    for path in sidecars:
        if stamps[path] is None:
            continue
        _require_unchanged(cache_path, cache_stamp)
        _require_unchanged(path, stamps[path])
        path.unlink()
        removed += 1

    _require_unchanged(cache_path, cache_stamp)
    after_bytes = cache_stamp[2] if cache_stamp is not None else 0
    return before_bytes, after_bytes, removed
