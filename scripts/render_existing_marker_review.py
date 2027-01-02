#!/usr/bin/env python3
"""Generate an offline HTML reviewer for exact image and original PDIC bytes."""
from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path

from PIL import Image, ImageOps

from prepare_existing_marker_reference import template_from_bytes
from picture_capture.geometry.layout_transform import LayoutTransform

HTML = Path(__file__).with_name("existing_marker_review.html")


def render(image_path, pdic_path, *, project, page, split, transform):
    image_raw = Path(image_path).read_bytes()
    pdic_raw = Path(pdic_path).read_bytes()
    reference = template_from_bytes(image_raw, Path(pdic_path), pdic_raw,
                                    project=project, page=page, split=split,
                                    transform=transform)
    with Image.open(io.BytesIO(image_raw)) as image:
        with LayoutTransform(transform).canonical_image_for_analysis(image) as canonical:
            with ImageOps.grayscale(canonical) as gray:
                width, height = gray.size
                buffer = io.BytesIO()
                gray.save(buffer, format="PNG")
    payload = {"reference": reference, "width": width, "height": height,
               "image": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")}
    # No user-controlled strings are interpolated into executable HTML/JS.
    encoded = base64.b64encode(json.dumps(payload, ensure_ascii=True,
                                          allow_nan=False).encode("utf-8")).decode("ascii")
    page_html = HTML.read_text(encoding="utf-8")
    if page_html.count("__PAYLOAD__") != 1:
        raise ValueError("invalid review HTML template")
    return page_html.replace("__PAYLOAD__", encoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("pdic", type=Path)
    parser.add_argument("--project", required=True)
    parser.add_argument("--page", required=True)
    parser.add_argument("--split", choices=("development", "validation"), required=True)
    parser.add_argument("--transform", choices=("identity", "mirror_x", "rotate_ccw90", "rotate_cw90"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = render(args.image, args.pdic, project=args.project, page=args.page,
                        split=args.split, transform=args.transform)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(result)
        return 0
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
