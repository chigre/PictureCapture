"""Local PC-Bench geometry-only pilot using the production ordinary detector.

No project open, truth read, OCR engine, persistent cache or sidecar writes.
The same fixed settings apply to every selected page; not full Profile replay.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from hashlib import sha256
from io import BytesIO
import json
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--revision", required=True, help="declared exact source revision")
    parser.add_argument("--split", choices=("train", "development", "test"), default="development")
    parser.add_argument("--columns", type=int, required=True)
    parser.add_argument("--character-height", type=int, required=True)
    parser.add_argument("--language", default="eng")
    args = parser.parse_args()
    if args.columns < 1 or args.character_height < 1:
        parser.error("columns and character-height must be positive")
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
        config = json.dumps(asdict(settings), sort_keys=True, ensure_ascii=True, allow_nan=False).encode("ascii")
        report = produce_predictions(
            args.manifest, split=args.split, revision=args.revision,
            config_sha256=sha256(config).hexdigest(),
            model_sha256=sha256(b"pc-bench:ordinary-geometry-only:no-ocr-model:v1").hexdigest(),
            detect=ordinary_geometry_detector(settings, services.processing),
            prediction_scope="geometry_only",
        )
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
