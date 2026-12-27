"""Local PC-Bench pilot using the production ordinary detector and optional local text OCR.

No project open, truth read, persistent cache or sidecar writes.
The same fixed settings apply to every selected page; not full Profile replay.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys

from picture_capture.quality.pc_bench import produce_predictions


def ordinary_geometry_detector(settings, processing):
    """Map each Entry's original XY using the established canonical geometry."""
    from PIL import Image

    def detect(data, _dictionary_id, _page_id):
        with BytesIO(data) as stream, Image.open(stream) as opened:
            # The production detector itself normalizes orientation/alpha.
            # Do not resize, convert or assign coordinates from list positions.
            entries, geometry = processing.detect_entries(
                opened, replace(settings), profile_page_index=0,
                page_sections=None, source_image_path=None,
            )
            rows = []
            for entry in entries:
                _u, v = geometry.source_to_canonical(int(entry.x), int(entry.y))
                col = processing.column_index_for_click(int(entry.x), geometry, int(entry.y))
                rows.append(dict(column=int(col), v=int(v), text=""))
            return rows

    return detect


def ordinary_text_detector(settings, processing):
    """Use production marker-text enrichment without changing source identity."""
    from PIL import Image
    from picture_capture.ocr_channel import resolve_ocr_channel_plan

    if resolve_ocr_channel_plan(settings).enabled_engines != ("tesseract",):
        raise ValueError("PC-Bench text pilot requires local Tesseract only")

    def detect(data, _dictionary_id, _page_id):
        with BytesIO(data) as stream, Image.open(stream) as opened:
            local = replace(settings)
            entries, geometry = processing.detect_entries(
                opened, local, profile_page_index=0,
                page_sections=None, source_image_path=None,
            )
            # The enrichment owner may sort entries. Retain each actual
            # Entry object and original XY, never join words by list index
            # or accept an XY swap between two distinct entries.
            from collections import Counter
            originals = tuple(entries)
            before = Counter((id(e), int(e.x), int(e.y)) for e in originals)
            if resolve_ocr_channel_plan(local).enabled_engines != ("tesseract",):
                raise RuntimeError("OCR channel changed during detection")
            recognized, _stats = processing.ocr_existing_entry_words_from_markers(
                opened, entries, local, [], profile_page_index=0,
                page_sections=None, profile_path=None, only_blank=False,
            )
            if Counter((id(e), int(e.x), int(e.y)) for e in recognized) != before:
                raise RuntimeError("Marker identity changed during text recognition")
            return [dict(
                column=int(processing.column_index_for_click(int(e.x), geometry, int(e.y))),
                v=int(geometry.source_to_canonical(int(e.x), int(e.y))[1]),
                text=str(e.word or ""),
            ) for e in recognized]

    return detect


def tesseract_model_digest(executable, tessdata, language):
    """Fingerprint explicit local executable and selected traineddata files.

    This is evidence of those file bytes, not a signature or complete native
    dependency inventory. The caller rechecks it after the prediction run.
    """
    from pathlib import Path
    import re
    from picture_capture.quality.pc_bench import sha256_stream

    languages = language.split("+")
    if not all(re.fullmatch(r"[A-Za-z0-9_]+", lang) for lang in languages):
        raise ValueError("Use explicit Tesseract language codes separated by +")
    executable, tessdata = Path(executable), Path(tessdata)
    if not executable.is_file() or not tessdata.is_dir():
        raise ValueError("Tesseract executable and tessdata directory must exist")
    paths = [("executable", executable)]
    paths.extend((lang, tessdata / (lang + ".traineddata")) for lang in sorted(set(languages)))
    # The production channel passes the tsv config; fingerprint it when present.
    config = tessdata / "configs" / "tsv"
    if config.is_file():
        paths.append(("configs/tsv", config))
    records = []
    for name, path in paths:
        if not path.is_file():
            raise ValueError("Required local Tesseract language data are missing")
        with path.open("rb") as stream:
            records.append((name, sha256_stream(stream)))
    return sha256(json.dumps(records, separators=(",", ":")).encode("ascii")).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--revision", required=True, help="declared exact source revision")
    parser.add_argument("--split", choices=("train", "development", "test"), default="development")
    parser.add_argument("--columns", type=int, required=True)
    parser.add_argument("--character-height", type=int, required=True)
    parser.add_argument("--language", default="eng")
    parser.add_argument("--text", action="store_true", help="opt in to local Tesseract headword OCR")
    parser.add_argument("--tesseract-executable", type=Path)
    parser.add_argument("--tessdata-dir", type=Path)
    args = parser.parse_args()
    if args.columns < 1 or args.character_height < 1:
        parser.error("columns and character-height must be positive")
    if args.text != bool(args.tesseract_executable and args.tessdata_dir):
        parser.error("--text requires both --tesseract-executable and --tessdata-dir")
    if not args.text and (args.tesseract_executable or args.tessdata_dir):
        parser.error("OCR model arguments require --text")
    # Keep Python diagnostic prints out of the prediction JSON stream.
    with redirect_stdout(sys.stderr):
        from picture_capture.bootstrap.core import build_core_services
        from picture_capture.models import AppSettings

        settings = AppSettings(
            detection_method="left_edge", columns=args.columns, layout_columns_policy="fixed",
            character_height=args.character_height, profile_page_pair_mode="same",
            ocr_language=args.language, ocr_engine="tesseract", ocr_replace=False,
            paddle_enable_lens=False, paddle_lens_mode="off",
            review_network_lookup_enabled=False, layout_mask_illustrations=False,
            layout_mask_illustrations_use_existing=False,
        )
        services = build_core_services()
        model = sha256(b"pc-bench:ordinary-geometry-only:no-ocr-model:v1").hexdigest()
        scope = "geometry_only"
        overrides = {}
        if args.text:
            executable = args.tesseract_executable.resolve(strict=True)
            tessdata = args.tessdata_dir.resolve(strict=True)
            model = tesseract_model_digest(executable, tessdata, args.language)
            settings = replace(settings, ocr_executable=str(executable),
                               tesseract_language=args.language,
                               paddle_use_paddleocr=False, paddle_compare_tesseract=True,
                               paddle_tesseract_rescue=False)
            # Explicit process-local overrides take precedence over machine
            # runtime settings; restore them even after an inference failure.
            overrides = {"PICTURE_CAPTURE_TESSERACT": str(executable),
                         "TESSDATA_PREFIX": str(tessdata)}
            scope = "geometry_and_text"
        previous = {key: os.environ.get(key) for key in overrides}
        try:
            os.environ.update(overrides)
            if args.text:
                from picture_capture.ocr.engines import tesseract_status
                status = tesseract_status(str(executable), args.language)
                if not status["available"] or Path(status["resolved"]).resolve() != executable:
                    raise ValueError("Explicit local Tesseract preflight failed")
                detect = ordinary_text_detector(settings, services.processing)
            else:
                detect = ordinary_geometry_detector(settings, services.processing)
            config = json.dumps(asdict(settings), sort_keys=True, ensure_ascii=True, allow_nan=False).encode("ascii")
            report = produce_predictions(
                args.manifest, split=args.split, revision=args.revision,
                config_sha256=sha256(config).hexdigest(), model_sha256=model,
                detect=detect, prediction_scope=scope,
            )
            if args.text and tesseract_model_digest(executable, tessdata, args.language) != model:
                raise ValueError("Tesseract model or executable changed during prediction")
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
