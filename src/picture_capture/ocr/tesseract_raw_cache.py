"""Optional, separately invalidated cache of *raw* Tesseract PSM records.

The main OCR cache currently only reuses Paddle records. Tesseract PSM 4/6
would rerun on every parser-only adjustment; this small engine-scoped sidecar
can reuse its exact pre-parser recognition records when explicitly enabled.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..io.formats import _file_bytes_equal, native_text_bytes, write_text_atomic
from .channel_policy import page_tesseract_psms
from .source_coordinate_persistence import image_cache_fingerprint
from ..preprocess.page_pixels import normalize_page_rgb


CACHE_FORMAT = "picture-capture-tesseract-raw-v1"
PAGE_BAND_SOURCE = "exact-tesseract-source-band-v1"


def source_band_signature(band: Any, transform_kind: str) -> str:
    """Fingerprint actual normalized OCR input and its box projection.

    Records are local to the band, not page coordinates. The caller attaches
    current page coordinates after reading them. Include the pre-normalization
    size used for source-to-canonical box projection as well as pixel content.
    """
    pixels = image_cache_fingerprint(
        band, normalize_rgb_fn=normalize_page_rgb, hash_module=hashlib,
    )
    params = (PAGE_BAND_SOURCE, pixels, tuple(band.size), str(transform_kind))
    return hashlib.sha256(json.dumps(params).encode("utf-8")).hexdigest()


def tesseract_variant_path(ocr_cache_path: Path) -> Path:
    return ocr_cache_path.with_name(ocr_cache_path.stem + "_tesseract_raw_v1.json")


def _engine_key(
    source_signature: str, *, language: str, executable: str,
    auto_psm: bool, fixed_psm: int, vertical: bool,
    engine_status: dict[str, Any] | None,
    line_merge_y_ratio: float | None = None,
) -> str:
    params = {
        "format": CACHE_FORMAT,
        "ocr_input_signature": str(source_signature),
        "language": str(language),
        "executable": str(executable),
        # Key on the PSMs actually run, not inactive configuration values.
        "effective_psms": page_tesseract_psms(
            vertical=vertical, auto_psm=auto_psm, fixed_psm=fixed_psm,
        ),
        # The stored text was grouped in source-band coordinates by
        # tesseract_runner. Canonical records alone do not prove parity of
        # regrouping after a transform. Invalidate when that grouping changes.
        "line_merge_y_ratio": line_merge_y_ratio,
        "vertical": bool(vertical),
        # Includes the installed binary/version reported by availability
        # diagnostics. An unknown engine version should be a cache miss if its
        # availability report changes, not a silent reuse.
        "engine_status": engine_status or {},
    }
    return hashlib.sha256(
        json.dumps(params, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


class TesseractRawCache:
    def __init__(
        self, ocr_cache_path: Path, source_signature: str, *,
        language: str, executable: str, auto_psm: bool, fixed_psm: int,
        vertical: bool, engine_status: dict[str, Any] | None = None,
        force_refresh: bool = False,
        line_merge_y_ratio: float | None = None,
    ):
        self.path = tesseract_variant_path(ocr_cache_path)
        self.require_band_signature = source_signature == PAGE_BAND_SOURCE
        self.key = _engine_key(
            source_signature, language=language, executable=executable,
            auto_psm=auto_psm, fixed_psm=fixed_psm, vertical=vertical,
            engine_status=engine_status, line_merge_y_ratio=line_merge_y_ratio,
        )
        self.records: dict[str, dict[str, Any]] = {}
        if not force_refresh and self.path.is_file():
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8"))
                if (
                    isinstance(payload, dict)
                    and payload.get("format") == CACHE_FORMAT
                    and payload.get("key") == self.key
                    and isinstance(payload.get("records"), dict)
                ):
                    self.records = dict(payload["records"])
            except (OSError, ValueError, TypeError):
                pass

    def read(self, column: int, psm: int, *, band_signature: str | None = None) -> tuple[list[dict[str, Any]], str] | None:
        item = self.records.get(f"{int(column)}:{int(psm)}")
        if not isinstance(item, dict):
            return None
        if self.require_band_signature and not band_signature:
            return None
        if band_signature is not None and item.get("band_signature") != band_signature:
            return None
        records, text = item.get("records"), item.get("text")
        if not isinstance(records, list) or not isinstance(text, str):
            return None
        if not all(
            isinstance(r, dict) and isinstance(r.get("text"), str)
            and isinstance(r.get("confidence"), (int, float))
            and isinstance(r.get("box"), list) and len(r["box"]) == 4
            and all(isinstance(coord, int) for coord in r["box"])
            for r in records
        ):
            return None
        return list(records), text

    def record(
        self, column: int, psm: int,
        canonical_records: list[dict[str, Any]], text: str,
        *, band_signature: str | None = None,
    ) -> None:
        if self.require_band_signature and not band_signature:
            return
        item = {"records": list(canonical_records), "text": str(text)}
        if band_signature is not None:
            item["band_signature"] = band_signature
        self.records[f"{int(column)}:{int(psm)}"] = item

    def save(self) -> None:
        payload = {
            "format": CACHE_FORMAT, "key": self.key, "records": self.records,
        }
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        # This derived cache needs no new publication when its exact native
        # bytes already match. Never adopt a symlink as an unchanged target.
        try:
            if not self.path.is_symlink() and self.path.is_file() and _file_bytes_equal(
                self.path, native_text_bytes(text),
            ):
                return
        except OSError:
            # Preserve the previous writer attempt for absent/unreadable files.
            pass
        write_text_atomic(self.path, text)
