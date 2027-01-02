"""Round 91: source scan edits must not publish stale OCR or marker geometry.

Streaming SHA-256 catches same-size rewrites that stat-only checks miss.
The checks remain optimistic, not cross-process compare-and-swap.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture.io.formats import read_pdic, write_pdic
from picture_capture.models import Entry
from picture_capture.ocr.batch_existing_entries import (
    _source_image_sha256, process_existing_pdic_page,
)
from picture_capture.ocr.text_io import export_ocred, import_ocred
from picture_capture.persistence.page_sections import (
    PageSection, read_page_sections, write_page_sections,
)


def _page(tmp_path):
    # BMP has fixed-size pixel payloads; pixel edits need not alter file size.
    page = tmp_path / "001.bmp"
    Image.new("RGB", (100, 120), "white").save(page)
    pdic = page.with_suffix(".PDIC")
    write_pdic(pdic, [Entry("original", 13, 37)], 100, ("001", "@", "@"))
    ocred = tmp_path / "QT" / "001.OCRed"
    ocred.parent.mkdir(parents=True, exist_ok=True)
    return page, pdic, ocred


def _repaint(page):
    with Image.open(page) as image:
        altered = image.copy()
    altered.putpixel((0, 0), (0, 0, 0))
    altered.save(page)


def _run(page, ocr, *, export=export_ocred, save=None, normalize=None):
    deps = {
        "pdic_path": lambda p: p.with_suffix(".PDIC"),
        "read_pdic": read_pdic,
        "Image": Image,
        "normalize_page_rgb": normalize or (lambda opened: opened.copy().convert("RGB")),
        "effective_page_settings": lambda settings, _size, _index: settings,
        "page_template_analysis_image": lambda image, _settings, _index: image,
        "read_page_sections": read_page_sections,
        "sort_entries_reading_order": lambda entries, _geo, _sections: entries,
        "derive_geometry": lambda *_args: object(),
        "ocr_entries": ocr,
        "qt_root": lambda root: root / "QT",
        "export_ocred": export,
        "write_pdic": save or write_pdic,
    }
    return process_existing_pdic_page(
        page, 0, page.parent, SimpleNamespace(), [],
        ("001", "@", "@"), deps=deps,
    )


@pytest.mark.parametrize("change", ["rewrite", "remove"])
def test_image_changed_during_inference_blocks_all_publication(tmp_path, change):
    page, pdic, ocred = _page(tmp_path)
    ocred.write_bytes(b"\xef\xbb\xbfmanual\r\n")
    before_pdic, before_ocred = pdic.read_bytes(), ocred.read_bytes()
    original_size = page.stat().st_size
    calls = []

    def ocr(image, entries, _settings, _rules, **_kwargs):
        assert image.size == (100, 120)
        assert [(e.x, e.y) for e in entries] == [(13, 37)]
        if change == "rewrite":
            _repaint(page)
            assert page.stat().st_size == original_size
        else:
            page.unlink()
        return ["stale-text"]

    with pytest.raises(RuntimeError, match="原始图像已被"):
        _run(page, ocr,
             export=lambda *_args: calls.append("ocred"),
             save=lambda *_args: calls.append("pdic"))
    assert calls == []
    assert pdic.read_bytes() == before_pdic
    assert ocred.read_bytes() == before_ocred


def test_image_changed_between_fingerprint_and_decode_is_rejected(tmp_path):
    page, pdic, ocred = _page(tmp_path)
    before_pdic = pdic.read_bytes()
    calls = []

    def decode_then_rewrite(opened):
        image = opened.copy().convert("RGB")
        _repaint(page)
        return image

    with pytest.raises(RuntimeError, match="原始图像已被其他操作修改"):
        _run(page, lambda *_args, **_kwargs: calls.append("ocr"),
             normalize=decode_then_rewrite,
             export=lambda *_args: calls.append("export"),
             save=lambda *_args: calls.append("pdic"))
    assert calls == []
    assert pdic.read_bytes() == before_pdic
    assert not ocred.exists()


@pytest.mark.parametrize("old_ocred", [None, b"\xef\xbb\xbfmanual-proofread\r\n"])
def test_image_replaced_during_export_compensates_ocred_exactly(
    tmp_path, old_ocred,
):
    page, pdic, ocred = _page(tmp_path)
    if old_ocred is not None:
        ocred.write_bytes(old_ocred)
    before_pdic = pdic.read_bytes()
    calls = []

    def export_then_edit_scan(path, texts):
        export_ocred(path, texts)
        calls.append("export")
        _repaint(page)

    with pytest.raises(RuntimeError, match="原始图像已被其他操作修改"):
        _run(page, lambda *_args, **_kwargs: ["new-text"],
             export=export_then_edit_scan,
             save=lambda *_args: calls.append("pdic"))
    assert calls == ["export"]
    assert pdic.read_bytes() == before_pdic
    assert (ocred.read_bytes() if ocred.exists() else None) == old_ocred
    assert not list(ocred.parent.glob(".001.OCRed.*.tmp"))


def test_image_and_ocred_both_modified_during_export_preserves_manual_ocred(
    tmp_path,
):
    page, pdic, ocred = _page(tmp_path)
    ocred.write_bytes(b"original")
    before_pdic = pdic.read_bytes()
    latest = b"000|`latest-human-proofreading\r\n"
    calls = []

    def export_then_two_edits(path, texts):
        export_ocred(path, texts)
        _repaint(page)
        path.write_bytes(latest)

    with pytest.raises(RuntimeError, match="OCRed 导出后内容与预期不符"):
        _run(page, lambda *_args, **_kwargs: ["stale"],
             export=export_then_two_edits,
             save=lambda *_args: calls.append("pdic"))
    assert calls == []
    assert ocred.read_bytes() == latest
    assert pdic.read_bytes() == before_pdic


def test_unchanged_scan_section_and_marker_xy_publish_normally(tmp_path):
    page, pdic, ocred = _page(tmp_path)
    write_page_sections(page, [PageSection(0, 75)])
    digest = _source_image_sha256(page)
    calls = []

    def ocr(image, entries, _settings, _rules, **kwargs):
        assert image.size == (100, 120)
        assert kwargs["page_sections"] == [PageSection(0, 75)]
        assert [(e.x, e.y) for e in entries] == [(13, 37)]
        return ["recognized"]

    def save(path, entries, width, pages):
        calls.append("pdic")
        assert width == 100
        return write_pdic(path, entries, width, pages)

    assert _run(page, ocr, save=save) == 1
    assert calls == ["pdic"]
    assert _source_image_sha256(page) == digest
    assert [(e.word, e.x, e.y) for e in read_pdic(pdic)] == [
        ("recognized", 13, 37)
    ]
    assert import_ocred(ocred) == ["recognized"]


def test_source_scan_guards_surround_decode_inference_and_publication():
    source = (
        Path(__file__).resolve().parents[1]
        / "src/picture_capture/ocr/batch_existing_entries.py"
    ).read_text(encoding="utf-8")
    assert "source_image_hash = _source_image_sha256(page)" in source
    assert "verify_page_sources()" in source
    assert "validate_page_context=verify_page_sources" in source
    # Check the real execution structure rather than indentation: both the
    # prepared-reader and legacy branches must follow post-decode verification.
    import ast
    tree = ast.parse(source)
    owner = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == "process_existing_pdic_page")
    decode = next(n for n in owner.body if isinstance(n, ast.With))
    region = next(n for n in owner.body if isinstance(n, ast.Try)
                  and any(isinstance(v, ast.Name) and v.id == "prepared_reader"
                          for v in ast.walk(n)))
    guard = next(n for n in region.body if isinstance(n, ast.Expr)
                 and isinstance(n.value, ast.Call)
                 and ast.unparse(n.value.func) == "verify_page_sources")
    branch = next(n for n in region.body if isinstance(n, ast.If)
                  and ast.unparse(n.test) == "prepared_reader is not None")
    assert decode.lineno < guard.lineno < branch.lineno
    assert any(isinstance(n, ast.Call) and ast.unparse(n.func) == "prepared_reader"
               for statement in branch.body for n in ast.walk(statement))
    assert any(isinstance(n, ast.Call) and ast.unparse(n.func) == "deps['ocr_entries']"
               for statement in branch.orelse for n in ast.walk(statement))
    publication = next(n for n in ast.walk(owner) if isinstance(n, ast.Call)
                       and ast.unparse(n.func) == "publish_existing_pdic_ocr")
    assert branch.lineno < publication.lineno
    assert any(k.arg == "validate_page_context" and ast.unparse(k.value) == "verify_page_sources"
               for k in publication.keywords)


def test_transient_atomic_scan_replacement_cannot_bind_wrong_decoded_pixels(tmp_path, monkeypatch):
    """A->B->A used to satisfy all path hashes while OCR observed B."""
    import os
    from picture_capture.ocr import batch_existing_entries as worker

    page, pdic, ocred = _page(tmp_path)
    ocred.write_bytes(b"manual")
    old_scan, old_pdic, old_ocred = page.read_bytes(), pdic.read_bytes(), ocred.read_bytes()
    alternate = tmp_path / "alternate.bmp"
    with Image.new("RGB", (100, 120), "black") as other:
        other.save(alternate)
    alternate_scan = alternate.read_bytes()
    calls = []
    actual_hash = worker._source_image_sha256

    def replace_scan(data):
        replacement = tmp_path / "replacement.bmp"
        replacement.write_bytes(data)
        os.replace(replacement, page)

    def switch_after_initial_hash(path):
        digest = actual_hash(path)
        if not calls:
            replace_scan(alternate_scan)
        calls.append("hash")
        return digest

    def decode_then_restore(opened):
        result = opened.copy().convert("RGB")
        assert result.getpixel((0, 0)) == (0, 0, 0)
        replace_scan(old_scan)
        calls.append("decode B")
        return result

    monkeypatch.setattr(worker, "_source_image_sha256", switch_after_initial_hash)
    try:
        with pytest.raises(RuntimeError, match="原始图像已被其他操作修改"):
            _run(page, lambda *_a, **_k: calls.append("ocr B") or ["from-B"],
                 normalize=decode_then_restore)
        assert "decode B" not in calls and "ocr B" not in calls
        assert pdic.read_bytes() == old_pdic
        assert ocred.read_bytes() == old_ocred
    finally:
        # The test owns both synthetic source versions, not the product.
        replace_scan(old_scan)


def test_inplace_transient_rewrite_during_bound_decode_cannot_publish(tmp_path):
    """A same-handle write/revert invalidates the actual decoder witness."""
    page, pdic, ocred = _page(tmp_path)
    ocred.write_bytes(b"manual")
    old_scan, old_pdic, old_ocred = page.read_bytes(), pdic.read_bytes(), ocred.read_bytes()
    calls, retained = [], []

    def rewrite_after_decode(opened):
        result = opened.copy().convert("RGB")
        retained.append(result)
        # An in-place write and restoration on the same inode, not a path
        # rename, must still change the handle's change-time witness.
        try:
            page.write_bytes(b"\x00" * len(old_scan))
            page.write_bytes(old_scan)
        except PermissionError as error:
            # A filesystem which excludes writes to an open decoder is
            # already protecting it. The attempted operation still must
            # not publish either OCR output or leak its private pixels.
            result.close()
            raise RuntimeError("原始图像已被其他操作修改：文件系统拒绝并发写入") from error
        return result

    try:
        with pytest.raises(RuntimeError, match="原始图像已被其他操作修改"):
            _run(page, lambda *_a, **_k: calls.append("ocr") or ["stale"],
                 normalize=rewrite_after_decode)
        assert calls == []
        assert len(retained) == 1
        with pytest.raises(ValueError, match="closed"):
            retained[0].getpixel((0, 0))
        assert pdic.read_bytes() == old_pdic
        assert ocred.read_bytes() == old_ocred
    finally:
        if page.read_bytes() != old_scan:
            page.write_bytes(old_scan)



def test_identical_scan_replacement_before_bound_decode_is_not_false_conflict(tmp_path, monkeypatch):
    import os
    from picture_capture.ocr import batch_existing_entries as worker

    page, pdic, _ = _page(tmp_path)
    original_bytes = page.read_bytes()
    original_hash = worker._source_image_sha256
    calls = []

    def replace_identical_after_initial_hash(path):
        digest = original_hash(path)
        if not calls:
            replacement = tmp_path / "identical.bmp"
            replacement.write_bytes(original_bytes)
            os.replace(replacement, page)
        calls.append(1)
        return digest

    monkeypatch.setattr(worker, "_source_image_sha256", replace_identical_after_initial_hash)
    assert _run(page, lambda *_a, **_k: ["valid"]) == 1
    assert page.read_bytes() == original_bytes
    assert [(e.word, e.x, e.y) for e in read_pdic(pdic)] == [("valid", 13, 37)]
