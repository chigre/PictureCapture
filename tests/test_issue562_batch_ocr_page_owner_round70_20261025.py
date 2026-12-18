"""Round 70: batch OCR page implementation lives in OCR, not the Tk controller."""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from picture_capture.models import Entry
from picture_capture.io.formats import read_pdic as real_read_pdic, write_pdic as real_write_pdic
from picture_capture.ocr.batch_existing_entries import process_existing_pdic_page
from picture_capture.ocr.text_io import export_ocred as real_export_ocred


def _test_deps(tmp_path: Path, events: list, *, fail_ocr: bool = False):
    def ocr_entries(_image, entries, _settings, _rules, **kwargs):
        events.append(("ocr", [(e.word, e.x, e.y) for e in entries]))
        assert kwargs["profile_page_index"] == 1
        assert kwargs["page_sections"] == ["section"]
        if fail_ocr:
            raise RuntimeError("injected OCR failure")
        return ["alpha", "beta"]

    def export_ocred(path, texts):
        events.append(("export", path, list(texts)))
        real_export_ocred(path, texts)

    def write_pdic(path, entries, width, pages):
        events.append((
            "write", path, [(e.word, e.x, e.y) for e in entries], width, pages,
        ))
        # Exercise the real disk contract: a successful callback must publish
        # a PDIC file for the post-commit integrity checks to inspect.
        real_write_pdic(path, entries, width, pages)

    return {
        # The initial page has no on-disk PDIC in this fixture; after the
        # writer returns, verify the real persisted records rather than
        # returning the stale source markers from the test double.
        "read_pdic": lambda _path: real_read_pdic(_path) if Path(_path).exists() else [
            Entry("original-a", 9, 14),
            Entry("original-b", 42, 78),
        ],
        "pdic_path": lambda page: page.with_suffix(".PDIC"),
        "Image": Image,
        "normalize_page_rgb": lambda image: image.copy().convert("RGB"),
        "effective_page_settings": lambda settings, _size, _index: settings,
        "page_template_analysis_image": lambda image, _settings, _index: image,
        "read_page_sections": lambda _page: ["section"],
        "sort_entries_reading_order": lambda entries, _geometry, _sections: entries,
        "derive_geometry": lambda _image, _settings: object(),
        "ocr_entries": ocr_entries,
        "qt_root": lambda _root: tmp_path / "qt",
        "export_ocred": export_ocred,
        "write_pdic": write_pdic,
    }


def test_existing_pdic_batch_page_preserves_order_source_xy_and_file_contract(tmp_path):
    page = tmp_path / "001.png"
    Image.new("RGB", (80, 120), "white").save(page)
    events = []
    settings = object()

    count = process_existing_pdic_page(
        page, 1, tmp_path, settings, [], ("001", "@", "002"),
        deps=_test_deps(tmp_path, events),
    )

    assert count == 2
    assert [event[0] for event in events] == ["ocr", "export", "write"]
    assert events[0][1] == [
        ("original-a", 9, 14),
        ("original-b", 42, 78),
    ]
    assert events[1] == ("export", tmp_path / "qt" / "001.OCRed", ["alpha", "beta"])
    assert events[2] == (
        "write", page.with_suffix(".PDIC"),
        [("alpha", 9, 14), ("beta", 42, 78)],
        80, ("001", "@", "002"),
    )
    assert [(e.word, e.x, e.y) for e in real_read_pdic(page.with_suffix(".PDIC"))] == [
        ("alpha", 9, 14), ("beta", 42, 78),
    ]
    assert page.with_suffix(".PDIC").read_text(encoding="utf-8").splitlines()[0].endswith(
        "#001#@#002"
    )


def test_batch_page_ocr_failure_does_not_publish_ocred_or_pdic(tmp_path):
    page = tmp_path / "001.png"
    Image.new("RGB", (80, 120), "white").save(page)
    events = []
    with pytest.raises(RuntimeError, match="injected OCR failure"):
        process_existing_pdic_page(
            page, 1, tmp_path, object(), [], ("001", "@", "002"),
            deps=_test_deps(tmp_path, events, fail_ocr=True),
        )
    assert [event[0] for event in events] == ["ocr"]


def test_controller_delegates_to_physical_ocr_page_owner():
    root = Path(__file__).resolve().parents[1] / "src/picture_capture"
    controller = (root / "ui/controllers/detection.py").read_text(encoding="utf-8")
    flow = (root / "ui/batch_ocr_flow.py").read_text(encoding="utf-8")
    leaf = (root / "ocr/batch_existing_entries.py").read_text(encoding="utf-8")
    assert "from ...ocr.batch_existing_entries import process_existing_pdic_page" in controller
    assert "return run_existing_pdic_batch(" in controller
    assert 'live["process_existing_pdic_page"](' in flow
    assert "foreground_page_edit=True, allow_pdic_edits=True," in flow
    assert "foreground_page_edit=True" not in leaf
    assert "def process_existing_pdic_page(" in leaf
    assert 'deps["ocr_entries"](' in leaf
    publication = (root / "ocr/batch_publication.py").read_text(encoding="utf-8")
    assert "publish_existing_pdic_ocr(" in leaf
    assert 'write_pdic=deps["write_pdic"]' in leaf
    assert "write_pdic(pdic_path, entries, image_width, pages_info)" in publication


def test_canonical_batch_reuses_geometry_and_preserves_published_bytes(tmp_path, monkeypatch):
    import hashlib
    from picture_capture import processing_core as core
    from picture_capture.models import AppSettings

    geometry_calls = []
    real_geometry = core._geometry_construction.derive_geometry

    def derive(*args, **kwargs):
        geometry_calls.append(1)
        return real_geometry(*args, **kwargs)

    monkeypatch.setattr(core._geometry_construction, "derive_geometry", derive)
    monkeypatch.setattr(core, "run_tesseract", lambda crop, *args, **kwargs:
                        hashlib.sha256(crop.tobytes()).hexdigest()[:16])
    settings = AppSettings(ocr_engine="tesseract", ocr_replace=False,
                           columns=1, manual_x=0, column_width=100,
                           start_y=0, follow_column_deformation=False)
    results = []
    for reuse in (False, True):
        root = tmp_path / ("prepared" if reuse else "legacy")
        root.mkdir()
        page = root / "001.png"
        image = Image.new("RGB", (100, 140), "white")
        from PIL import ImageDraw
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 20, 50, 33), fill="black")
        draw.rectangle((15, 80, 65, 90), fill="black")
        image.save(page)
        image.close()
        real_write_pdic(page.with_suffix(".PDIC"), [
            Entry("before-b", 15, 78), Entry("before-a", 10, 18),
        ], 100, ("001", "@", "002"))
        deps = _test_deps(root, [])
        for name in ("normalize_page_rgb", "effective_page_settings",
                     "page_template_analysis_image", "derive_geometry",
                     "sort_entries_reading_order", "ocr_entries"):
            deps[name] = getattr(core, name)
        deps["read_pdic"] = real_read_pdic
        deps["read_page_sections"] = lambda _: []
        if not reuse:
            deps["ocr_entries"] = lambda *args, **kwargs: core.ocr_entries(*args, **kwargs)
        assert (core._batch_prepared_ocr_reader(deps) is not None) == reuse
        geometry_calls.clear()
        assert process_existing_pdic_page(
            page, 1, root, settings, [], ("001", "@", "002"), deps=deps,
        ) == 2
        assert len(geometry_calls) == (1 if reuse else 2)
        results.append((page.with_suffix(".PDIC").read_bytes(),
                        (root / "qt" / "001.OCRed").read_bytes()))
    assert results[0] == results[1]


@pytest.mark.parametrize("failure", [False, True])
def test_batch_decoded_buffers_released_before_publication_or_on_failure(tmp_path, failure):
    page = tmp_path / "001.png"
    Image.new("RGB", (80, 120), "white").save(page)
    deps = _test_deps(tmp_path, [], fail_ocr=failure)
    owned = []

    def normalized(image):
        result = image.convert("RGB")
        owned.append(result)
        return result

    def template(image, *_args):
        result = image.copy()
        owned.append(result)
        return result

    def assert_closed():
        assert len(owned) == 2
        for image in owned:
            with pytest.raises(ValueError):
                image.getpixel((0, 0))

    original_export = deps["export_ocred"]
    def export(*args, **kwargs):
        assert_closed()
        return original_export(*args, **kwargs)

    deps.update(normalize_page_rgb=normalized, page_template_analysis_image=template,
                export_ocred=export)
    if failure:
        with pytest.raises(RuntimeError, match="injected OCR failure"):
            process_existing_pdic_page(
                page, 1, tmp_path, object(), [], ("001", "@", "002"), deps=deps)
        assert not (tmp_path / "qt" / "001.OCRed").exists()
    else:
        assert process_existing_pdic_page(
            page, 1, tmp_path, object(), [], ("001", "@", "002"), deps=deps) == 2
    assert_closed()


@pytest.mark.parametrize("alias", [False, True])
def test_batch_decoder_released_before_inference_unless_transferred(tmp_path, alias):
    page = tmp_path / "001.png"
    with Image.new("RGB", (80, 120), "white") as fixture:
        fixture.save(page)
    deps = _test_deps(tmp_path, [])
    decoders = []
    original_ocr = deps["ocr_entries"]

    def normalize(opened):
        opened.load()
        decoders.append(opened)
        return opened if alias else opened.copy()

    def recognize(image, *args, **kwargs):
        assert image.getpixel((0, 0)) == (255, 255, 255)
        if not alias:
            with pytest.raises(ValueError):
                decoders[0].getpixel((0, 0))
        else:
            assert image is decoders[0]
        return original_ocr(image, *args, **kwargs)

    deps.update(normalize_page_rgb=normalize, ocr_entries=recognize)
    assert process_existing_pdic_page(
        page, 1, tmp_path, object(), [], ("001", "@", "002"), deps=deps) == 2
    with pytest.raises(ValueError):
        decoders[0].getpixel((0, 0))


def test_batch_normalizer_failure_releases_retained_decoder(tmp_path):
    page = tmp_path / "001.png"
    with Image.new("RGB", (80, 120), "white") as fixture:
        fixture.save(page)
    deps = _test_deps(tmp_path, [])
    decoders = []
    def normalize(opened):
        opened.load()
        decoders.append(opened)
        raise RuntimeError("normalization failed")
    deps["normalize_page_rgb"] = normalize
    with pytest.raises(RuntimeError, match="normalization failed"):
        process_existing_pdic_page(
            page, 1, tmp_path, object(), [], ("001", "@", "002"), deps=deps)
    assert len(decoders) == 1
    with pytest.raises(ValueError):
        decoders[0].getpixel((0, 0))


@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("failure", [False, True])
def test_batch_template_pixels_released_before_recognition(tmp_path, alias, failure):
    page = tmp_path / "001.png"
    with Image.new("RGB", (80, 120), "white") as fixture:
        fixture.save(page)
    deps = _test_deps(tmp_path, [], fail_ocr=failure)
    source = []
    templates = []
    normalize = deps["normalize_page_rgb"]
    recognize = deps["ocr_entries"]

    def normalized(opened):
        image = normalize(opened)
        source.append(image)
        return image

    def template(image, *_args):
        result = image if alias else image.copy()
        templates.append(result)
        return result

    def ocr(image, *args, **kwargs):
        assert image is source[0]
        assert image.getpixel((0, 0)) == (255, 255, 255)
        if alias:
            assert templates[0] is image
        else:
            with pytest.raises(ValueError):
                templates[0].getpixel((0, 0))
        return recognize(image, *args, **kwargs)

    deps.update(normalize_page_rgb=normalized,
                page_template_analysis_image=template, ocr_entries=ocr)
    try:
        if failure:
            with pytest.raises(RuntimeError, match="injected OCR failure"):
                process_existing_pdic_page(
                    page, 1, tmp_path, object(), [], ("001", "@", "002"), deps=deps)
            assert not (tmp_path / "qt" / "001.OCRed").exists()
            assert not page.with_suffix(".PDIC").exists()
        else:
            assert process_existing_pdic_page(
                page, 1, tmp_path, object(), [], ("001", "@", "002"), deps=deps) == 2
        assert len(source) == len(templates) == 1
        for image in source + templates:
            with pytest.raises(ValueError):
                image.getpixel((0, 0))
    finally:
        for image in source + templates:
            image.close()

def test_post_commit_discards_checked_snapshots_before_final_source_hash(tmp_path, monkeypatch):
    from picture_capture.ocr import batch_existing_entries as worker
    from collections import Counter

    page = tmp_path / "001.png"
    with Image.new("RGB", (80, 120), "white") as fixture:
        fixture.save(page)
    deps = _test_deps(tmp_path, [])
    post_commit = False
    live = Counter()
    observed = []
    read_bytes = Path.read_bytes
    publish = worker.publish_existing_pdic_ocr
    source_hash = worker._source_image_sha256

    class Snapshot(bytes):
        def __new__(cls, value, kind):
            obj = super().__new__(cls, value)
            obj.kind = kind
            live[kind] += 1
            return obj

        def __del__(self):
            live[self.kind] -= 1

    def observed_read(path):
        raw = read_bytes(path)
        kind = path.suffix.casefold()
        if post_commit and kind in (".pdic", ".ocred"):
            return Snapshot(raw, kind)
        return raw

    def observed_publish(*args, **kwargs):
        nonlocal post_commit
        publish(*args, **kwargs)
        post_commit = True

    def observed_hash(path):
        if post_commit:
            # Exactly one PDIC comparison baseline is still needed after
            # this hash. The already checked OCRed copy is not.
            observed.append((live[".pdic"], live[".ocred"]))
        return source_hash(path)

    monkeypatch.setattr(Path, "read_bytes", observed_read)
    monkeypatch.setattr(worker, "publish_existing_pdic_ocr", observed_publish)
    monkeypatch.setattr(worker, "_source_image_sha256", observed_hash)
    assert process_existing_pdic_page(
        page, 1, tmp_path, object(), [], ("001", "@", "002"), deps=deps) == 2
    assert observed == [(1, 0)]
    assert not any(live.values())


@pytest.mark.parametrize("mode", ["unmasked", "masked", "injected"])
def test_batch_geometry_borrows_only_canonical_unmasked_private_source(tmp_path, monkeypatch, mode):
    from picture_capture import processing_core as core
    from picture_capture.models import AppSettings

    page = tmp_path / "001.png"
    with Image.new("RGB", (100, 160), "white") as fixture:
        fixture.putpixel((12, 5), (23, 34, 56))
        fixture.save(page)
    before = page.read_bytes()
    settings = AppSettings(columns=1, layout_columns_policy="fixed", column_width=100,
                           manual_x=0, profile_header_mode="present" if mode == "masked" else "auto")
    real_write_pdic(page.with_suffix(".PDIC"), [
        Entry("before-a", 9, 30), Entry("before-b", 42, 78),
    ], 100, ("001", "@", "002"))
    deps = _test_deps(tmp_path, [])
    for name in ("normalize_page_rgb", "effective_page_settings", "page_template_analysis_image",
                 "derive_geometry", "sort_entries_reading_order"):
        deps[name] = getattr(core, name)
    deps["read_page_sections"] = lambda _: []
    if mode == "injected":
        def injected(image, effective):
            result = core.derive_geometry(image, effective)
            image.putpixel((12, 5), (250, 1, 1))
            return result
        deps["derive_geometry"] = injected
    def recognize(image, entries, *_args, **_kwargs):
        # A geometry-only mask or injected writable collaborator cannot
        # modify the normalized pixels used for actual OCR.
        assert image.getpixel((12, 5)) == (23, 34, 56)
        return ["alpha", "beta"]
    deps["ocr_entries"] = recognize
    copies = []
    original_copy = Image.Image.copy

    def observe(image, *args, **kwargs):
        if image.size == (100, 160):
            copies.append(image.mode)
        return original_copy(image, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "copy", observe)
    assert process_existing_pdic_page(
        page, 1, tmp_path, settings, [], ("001", "@", "002"), deps=deps,
    ) == 2
    assert copies == ([] if mode == "unmasked" else ["RGB"])
    assert page.read_bytes() == before
    assert [(entry.word, entry.x, entry.y) for entry in real_read_pdic(page.with_suffix(".PDIC"))] == [
        ("alpha", 9, 30), ("beta", 42, 78),
    ]
    assert (tmp_path / "qt" / "001.OCRed").read_text(encoding="utf-8").splitlines() == ["000|`alpha", "001|`beta"]
