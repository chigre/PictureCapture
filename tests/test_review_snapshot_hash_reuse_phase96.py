"""Page-wide immutable hashes are computed once, with unchanged drift checks."""
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from picture_capture.proofreading import review_risk_snapshot as owner
from picture_capture.proofreading.review_risk import ReviewRisk


def _fixture(root, monkeypatch, count=20, sectioned=False):
    root = root.resolve()
    image, cache, pdic = root / "page.png", root / "page.json", root / "page.pdic"
    section, origin = root / "section.json", root / "origin.json"
    rows, witnesses, saved = [], [], []
    sec = "section-1" if sectioned else "whole-page"
    for i in range(count):
        word = f"word{i}"
        cid = f"c{i}"
        rows.append(dict(candidate_id=cid, source_x=10, source_y=i,
                         coordinate_space="source_image_pixels", position_variant="refined",
                         selected=True, word=word, final_engine="paddle",
                         decision_reason="dual_agree_higher_quality", needs_review=bool(i % 2),
                         issue_types=["OCR_CONFLICT"] if i % 2 else [],
                         paddle=dict(accepted=True, lemma=word, confidence=.98),
                         tesseract=dict(accepted=True, lemma=word, confidence=.97)))
        witnesses.append(dict(candidate_id=cid, source_x=10, source_y=i, section_key=sec))
        saved.append(SimpleNamespace(x=10, y=i, word=word))
    image.write_bytes(b"synthetic source bytes")
    cache.write_text(json.dumps(dict(review_candidates=rows)), encoding="utf-8")
    pdic.write_bytes(b"synthetic PDIC bytes")
    if sectioned:
        section.write_bytes(b"synthetic SECTION bytes")
    def digest(path):
        return sha256(path.read_bytes()).hexdigest()
    origin.write_text(json.dumps(dict(format=owner._FORMAT, project_key=str(root),
        page_key=image.name, cache_sha256=digest(cache), pdic_sha256=digest(pdic),
        image_sha256=digest(image), section_sha256=digest(section) if sectioned else None,
        witnesses=witnesses)), encoding="utf-8")
    monkeypatch.setattr(owner, "ocr_cache_root", lambda project: root)
    monkeypatch.setattr(owner, "pdic_path_for_image", lambda page: pdic)
    monkeypatch.setattr(owner, "page_sections_read_path_for_image", lambda page: section)
    monkeypatch.setattr(owner, "review_risk_witness_path", lambda path: origin)
    monkeypatch.setattr(owner, "read_pdic", lambda path: saved)
    monkeypatch.setattr(owner, "section_keys_for_source_points",
                        lambda image, section, points: dict.fromkeys(points, sec))
    return (root, image, cache, pdic), (image, cache, pdic, section, origin)


@pytest.mark.parametrize("count", [1, 20, 500])
@pytest.mark.parametrize("sectioned", [False, True])
def test_page_digest_count_is_independent_of_candidate_count(tmp_path, monkeypatch, count, sectioned):
    args, paths = _fixture(tmp_path, monkeypatch, count, sectioned)
    hashed = []
    native = owner._sha
    def observed(data):
        hashed.append(data)
        return native(data)
    monkeypatch.setattr(owner, "_sha", observed)
    before = {p: p.read_bytes() for p in paths if p.exists()}
    result = owner._snapshot(*args)
    assert len(result) == count
    for i in range(count):
        risk = ReviewRisk("priority", ("NEEDS_REVIEW", "OCR_CONFLICT")) if i % 2 else ReviewRisk(
            "normal", ("CURRENT_DUAL_AGREEMENT",))
        assert result[(10, i, f"word{i}")] == ("section-1" if sectioned else "whole-page", risk)
    assert hashed == [before[p] for p in (paths[1], paths[2], paths[0]) + ((paths[3],) if sectioned else ())]
    assert {p: p.read_bytes() for p in paths if p.exists()} == before


@pytest.mark.parametrize("changed", ["image", "cache", "pdic", "section", "origin"])
def test_late_file_change_still_invalidates_entire_page(tmp_path, monkeypatch, changed):
    args, paths = _fixture(tmp_path, monkeypatch, sectioned=True)
    path = dict(zip(("image", "cache", "pdic", "section", "origin"), paths))[changed]
    native = owner.classify_review_risk
    def classify(candidate, *, provenance):
        path.write_bytes(path.read_bytes() + b" ")
        return native(candidate, provenance=provenance)
    monkeypatch.setattr(owner, "classify_review_risk", classify)
    assert owner._snapshot(*args) == {}


@pytest.mark.parametrize("changed", ["image", "cache", "pdic", "section"])
def test_existing_stale_source_never_reaches_classifier(tmp_path, monkeypatch, changed):
    args, paths = _fixture(tmp_path, monkeypatch, sectioned=True)
    path = dict(zip(("image", "cache", "pdic", "section", "origin"), paths))[changed]
    path.write_bytes(path.read_bytes() + b" ")
    def forbidden(*args, **kwargs):
        pytest.fail("stale evidence reached classifier")
    monkeypatch.setattr(owner, "classify_review_risk", forbidden)
    assert owner._snapshot(*args) == {}
