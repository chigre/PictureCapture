"""Offline HTML renderer payload and immutable input tests (not browser E2E)."""
import base64
import io
import json
from pathlib import Path
import re
import sys

import numpy as np
from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from render_existing_marker_review import render
from test_existing_marker_study_phase55 import fixture, spec


def decode(html):
    encoded = re.search(r'<script id="review-data" type="application/octet-stream">([A-Za-z0-9+/=]+)</script>', html).group(1)
    return json.loads(base64.b64decode(encoded))


@pytest.mark.parametrize("transform", ["identity", "mirror_x", "rotate_ccw90", "rotate_cw90"])
def test_review_payload_matches_canonical_pixels(tmp_path, transform):
    fixture(tmp_path, transform, "utf-16")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    page = render(tmp_path/"page.png", tmp_path/"page.pdic", project="book",
                  page="001", split="validation", transform=transform)
    data = decode(page)
    ref = data["reference"]
    assert (data["width"], data["height"]) == (130, 170)
    assert ref["image_sha256"] == spec(tmp_path/"page.png")["sha256"]
    assert ref["pdic_sha256"] == spec(tmp_path/"page.pdic")["sha256"]
    assert ref["markers"][0]["canonical_xy_for_review"] == [15, 32]
    assert ref["markers"][0]["word"] == "啁𠯩"
    assert ref["markers"][0]["acceptable_y"] is None
    assert ref["complete_page_reviewed"] is False and ref["split"] == "validation"
    with Image.open(io.BytesIO(base64.b64decode(data["image"].split(",", 1)[1]))) as gray:
        expected = np.full((170, 130), 255, dtype=np.uint8)
        expected[40:61, 15:85] = 0
        assert np.array_equal(np.asarray(gray), expected)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_untrusted_word_and_project_not_in_executable_markup(tmp_path):
    fixture(tmp_path)
    word = "</script><img src=x onerror=alert(1)>"
    (tmp_path/"page.pdic").write_text(word+"#15#32\n", encoding="utf-8")
    project = "</script><script>alert(2)</script>"
    page = render(tmp_path/"page.png", tmp_path/"page.pdic", project=project,
                  page="001", split="development", transform="identity")
    assert word not in page and project not in page
    assert decode(page)["reference"]["markers"][0]["word"] == word
    assert decode(page)["reference"]["project"] == project
    assert "connect-src 'none'" in page and "innerHTML" not in page
