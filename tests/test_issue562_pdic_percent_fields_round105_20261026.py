"""Round 105: persisted PDIC percentages must match original image pixels.

read_pdic deliberately ignores X/Y percentage columns; a faulty batch writer
could save correct text and pixel coordinates but corrupt PicDic export data.
The post-save worker must detect that mismatch without a unilateral rollback.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture.io.formats import read_pdic, write_pdic
from picture_capture.models import Entry
from picture_capture.ocr.batch_existing_entries import process_existing_pdic_page
from picture_capture.ocr.text_io import export_ocred, import_ocred, render_ocred_bytes
from picture_capture.persistence.page_sections import (
    PageSection, read_page_sections, write_page_sections,
)


PAGES = ("001", "@", "@")


@pytest.mark.parametrize("fault", [
    "wrong_x_percent", "wrong_y_percent", "invalid_percent",
    "extra_field", "wrong_width", "none",
])
@pytest.mark.parametrize(("raw_word", "pdic_word", "ocred_word"), [
    ("recognized", "recognized", "recognized"),
    ("中#文\u2028後\r\n续\x85词", "中＃文 後  续 词", "中#文 後  续 词"),
])
def test_batch_reopen_verifies_full_pdic_serialization(
    tmp_path, fault, raw_word, pdic_word, ocred_word,
):
    page = tmp_path / "001.bmp"
    Image.new("RGB", (100, 120), "white").save(page)
    original_image = page.read_bytes()
    write_page_sections(page, [PageSection(0, 75)])
    pdic = page.with_suffix(".PDIC")
    write_pdic(pdic, [Entry("before", 17, 43), Entry("second before", 28, 68)], 100, PAGES)
    ocred = tmp_path / "QT" / "001.OCRed"
    ocred.parent.mkdir(parents=True, exist_ok=True)
    ocred.write_bytes(b"000|`reviewed-before\r\n")

    def writer(path, entries, width, pages):
        if fault == "wrong_width":
            return write_pdic(path, entries, width * 2, pages)
        result = write_pdic(path, entries, width, pages)
        if fault != "none":
            lines = path.read_text(encoding="utf-8").splitlines()
            fields = lines[0].split("#")
            if fault == "wrong_x_percent":
                fields[3] = "99"
            elif fault == "wrong_y_percent":
                fields[4] = "88"
            elif fault == "invalid_percent":
                fields[3] = "NaN"
            elif fault == "extra_field":
                fields.append("unexpected")
            lines[0] = "#".join(fields)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return result

    def recognize(_image, entries, _settings, _rules, **kwargs):
        assert kwargs["page_sections"] == [PageSection(0, 75)]
        assert [(e.x, e.y) for e in entries] == [(17, 43), (28, 68)]
        return [raw_word, "第二#条"]

    deps = {
        "pdic_path": lambda path: path.with_suffix(".PDIC"),
        "read_pdic": read_pdic,
        "Image": Image,
        "normalize_page_rgb": lambda opened: opened.copy().convert("RGB"),
        "effective_page_settings": lambda settings, _size, _index: settings,
        "page_template_analysis_image": lambda image, _settings, _index: image,
        "read_page_sections": read_page_sections,
        "sort_entries_reading_order": lambda entries, _geo, _sections: entries,
        "derive_geometry": lambda *_args: object(),
        "ocr_entries": recognize,
        "qt_root": lambda root: root / "QT",
        "export_ocred": export_ocred,
        "write_pdic": writer,
    }

    def run():
        return process_existing_pdic_page(
            page, 0, tmp_path, SimpleNamespace(), [], PAGES, deps=deps,
        )

    if fault == "none":
        assert run() == 2
        assert pdic.read_text(encoding="utf-8").splitlines() == [
            f"{pdic_word}#17#43#17#43#001#@#@", "第二＃条#28#68#28#68#001#@#@",
        ]
    else:
        # The permissive legacy reader alone would not catch these faults.
        assert [(e.word, e.x, e.y) for e in read_pdic(pdic)] == [
            ("before", 17, 43), ("second before", 28, 68),
        ]
        with pytest.raises(RuntimeError, match="PDIC 序列化字段与本次 OCR 结果不一致"):
            run()

    # Once the writer returns, never roll back OCRed alone.
    assert [(e.word, e.x, e.y, e.current_page) for e in read_pdic(pdic)] == [
        (pdic_word, 17, 43, "001"), ("第二＃条", 28, 68, "001"),
    ]
    assert ocred.read_bytes() == render_ocred_bytes([ocred_word, "第二#条"])
    assert import_ocred(ocred) == [ocred_word, "第二#条"]
    assert page.read_bytes() == original_image
    assert read_page_sections(page) == [PageSection(0, 75)]
    assert not list(ocred.parent.glob(".001.OCRed.*.tmp"))

@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
@pytest.mark.parametrize("fault", ["none", "extra", "missing", "reversed", "percent"])
def test_serialized_row_comparison_keeps_all_fields_and_order(encoding, fault):
    from picture_capture.ocr.batch_existing_entries import _verify_pdic_serialized_rows

    entries = [Entry(" 中#文\n", 17, 43), Entry("café", 23, 45)]
    rows = ["中＃文#17#43#17#43#001#@#@", "café#23#45#23#45#001#@#@"]
    if fault == "extra":
        rows.append("unexpected")
    elif fault == "missing":
        rows.pop()
    elif fault == "reversed":
        rows.reverse()
    elif fault == "percent":
        rows[1] = rows[1].replace("#23#45#001", "#23#99#001")
    snapshot = ("\r\n \r\n".join(rows) + "\r\n").encode(encoding)
    if fault == "none":
        _verify_pdic_serialized_rows(snapshot, entries, 100, PAGES)
    else:
        with pytest.raises(RuntimeError, match="PDIC 序列化字段与本次 OCR 结果不一致"):
            _verify_pdic_serialized_rows(snapshot, entries, 100, PAGES)


def test_serialized_row_comparison_does_not_hide_later_invalid_entry():
    from picture_capture.ocr.batch_existing_entries import _verify_pdic_serialized_rows

    entries = [Entry("valid", 1, 2), SimpleNamespace(word=None, x=1, y=2)]
    with pytest.raises(AttributeError):
        _verify_pdic_serialized_rows(b"mismatch", entries, 100, PAGES)
