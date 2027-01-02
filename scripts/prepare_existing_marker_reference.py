#!/usr/bin/env python3
"""Prepare an incomplete, read-only PDIC reference annotation template.

No predicted coordinates or labels are generated. Reviewers must inspect
the source page, independently supply geometry and acceptable canonical Y,
and explicitly attest completeness before use in a study.
"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

from PIL import Image

from evaluate_page_detection_study import digest, nonblank, require
from picture_capture.geometry.layout_transform import LayoutTransform
from picture_capture.io.formats import parse_pdic_bytes


def template(image_path, pdic_path, *, project, page, split, transform):
    return template_from_bytes(Path(image_path).read_bytes(), Path(pdic_path),
                               Path(pdic_path).read_bytes(), project=project,
                               page=page, split=split, transform=transform)


def template_from_bytes(image_raw, pdic_path, pdic_raw, *, project, page, split, transform):
    """Bind the exact captured input bytes; callers may render those same bytes."""
    require(all(nonblank(v) for v in (project, page)), "project and page required")
    require(split in ("development", "validation"), "invalid split")
    mapping = LayoutTransform(transform)
    with Image.open(io.BytesIO(image_raw)) as image:
        require(getattr(image, "n_frames", 1) == 1, "single image frame required")
        size = image.size
        image.load()
    entries = parse_pdic_bytes(Path(pdic_path), pdic_raw)
    require(bool(entries), "empty PDIC")
    markers, coords = [], set()
    for index, entry in enumerate(entries):
        xy = (entry.x, entry.y)
        require(all(0 <= v < bound for v, bound in zip(xy, size)),
                "original PDIC coordinate outside source image")
        require(xy not in coords, "duplicate original PDIC coordinate")
        coords.add(xy)
        u, v = mapping.source_to_canonical_point(*xy, size)
        markers.append({
            "pdic_index": index, "id": f"pdic-{index:06d}",
            "word": entry.word, "source_xy": list(xy),
            "canonical_xy_for_review": [u, v],
            "lane": None, "line_height": None,
            "column_left": None, "column_right": None,
            "lower_bound": None, "upper_bound": None, "acceptable_y": None,
        })
    return {
        "format": "picture-capture-existing-marker-reference-v1",
        "project": project, "page": page, "split": split,
        "reviewer": "", "label_source": None, "complete_page_reviewed": False,
        "image_sha256": digest(image_raw), "pdic_sha256": digest(pdic_raw),
        "source_size": list(size), "transform": mapping.kind,
        "markers": markers,
        "review_instructions": [
            "Review the actual image and every original PDIC row independently.",
            "Do not change pdic_index, word, source_xy or image/PDIC digests.",
            "Supply lane and fixed canonical geometry from the reviewed page.",
            "Supply inclusive acceptable_y interval in canonical coordinates.",
            "Canonical coordinate hint is the original marker, not a reference label.",
            "Set reviewer, label_source=independent_manual_review and complete_page_reviewed=true only after independent review.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("pdic", type=Path)
    parser.add_argument("--project", required=True)
    parser.add_argument("--page", required=True)
    parser.add_argument("--split", choices=("development", "validation"), required=True)
    parser.add_argument("--transform", choices=("identity", "mirror_x",
                        "rotate_ccw90", "rotate_cw90"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        doc = template(args.image, args.pdic, project=args.project, page=args.page,
                       split=args.split, transform=args.transform)
        payload = json.dumps(doc, ensure_ascii=True, indent=2, allow_nan=False)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(payload + "\n")
        return 0
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
