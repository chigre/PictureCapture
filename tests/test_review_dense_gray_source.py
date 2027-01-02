"""Dense fixed-zoom Review strips preserve pixels, ownership and fallbacks."""
from contextlib import closing
from dataclasses import dataclass, replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from picture_capture.preprocess.page_pixels import normalize_page_rgb
from picture_capture.ui import rgb_resize as owner


@pytest.mark.parametrize("zoom", [0.15, 0.35, 0.6, 0.9])
@pytest.mark.parametrize("box", [(0, 0, 160, 30), (-8, -4, 152, 26), (50, 95, 210, 125)])
def test_dense_plane_matches_original_strip_and_rgb_output(zoom, box):
    pixels = np.random.default_rng(541).integers(0, 256, (110, 180), dtype=np.uint8)
    with closing(Image.fromarray(pixels).convert("RGB")) as page:
        with closing(owner.dense_review_gray_source(page, [box] * 64, grayscale=True, zoom=zoom)) as gray:
            with closing(page.crop(box)) as historical, closing(gray.crop(box)) as staged:
                size = tuple(max(1, round(n * zoom)) for n in historical.size)
                with closing(owner.resize_review_crop(historical, size, Image.Resampling.LANCZOS, grayscale=True)) as expected:
                    with closing(owner.finish_compact_review_crop(staged, size, Image.Resampling.LANCZOS)) as actual:
                        assert actual.mode == "RGB"
                        assert actual.size == expected.size
                        assert actual.tobytes() == expected.tobytes()
        assert page.getpixel((0, 0)) == (int(pixels[0, 0]),) * 3


@pytest.mark.parametrize("gray,zoom,boxes", [
    (False, 0.5, [(0, 0, 160, 30)] * 64),
    (True, 1.0, [(0, 0, 160, 30)] * 64),
    (True, 0.5, [(0, 0, 160, 30)]),
    (True, 0.5, [(0.0, 0, 160, 30)] * 64),
    (True, 0.5, [(0, 0, 0, 30)] * 64),
    (True, 0.5, [None] * 64),
    (True, 0.99999, [(0, 0, 160, 30)] * 64),
])
def test_dense_plane_rejects_unproven_or_unprofitable_paths(gray, zoom, boxes):
    with closing(Image.new("RGB", (180, 110), (123, 123, 123))) as page:
        assert owner.dense_review_gray_source(page, boxes, grayscale=gray, zoom=zoom) is None
        assert page.getpixel((0, 0)) == (123, 123, 123)


@pytest.mark.parametrize("terminal", ["success", "cancel", "failure"])
@pytest.mark.parametrize("auto", [False, True])
def test_dense_worker_closes_full_page_and_plane_before_publish(tmp_path, monkeypatch, terminal, auto):
    from picture_capture.ui import review_workspace_workflow as flow
    from picture_capture.ui.overlay_layout_helpers import review_auto_fit_zoom

    @dataclass
    class Row:
        x: int = 0
        y: int = 0
        word: str = "字"

    @dataclass
    class Settings:
        review_zoom_percent: float = 50

    pixels = np.random.default_rng(31).integers(0, 256, (110, 180), dtype=np.uint8)
    path = tmp_path / "dense.png"
    with closing(Image.fromarray(pixels)) as source:
        source.save(path)
    rows = [Row(y=i) for i in range(64)]
    callbacks, pages, planes, strips = [], [], [], []
    parent = SimpleNamespace(
        project=object(), current_page=path, current_index=0, image=object(),
        settings=Settings(), canvas=SimpleNamespace(winfo_width=lambda: 800),
        _ordered_entries_reading_order=lambda: rows,
        _start_ui_worker=lambda key, work, done, fail: callbacks.append(work),
    )
    view = SimpleNamespace(
        parent=parent, vars=[], active_index=0, _filter_rows_active=False,
        review_zoom_auto=auto, review_zoom=0.5, _prefetch_closed=False,
        _review_render_worker_key="dense", _bound_row_entries=lambda: [],
        _review_image_area_width=lambda: 80,
    )

    def context(image, *args):
        pages.append(image)
        return None, None

    def box(row, geometry, image, *args, **kwargs):
        assert image.getpixel((0, 0)) == (int(pixels[0, 0]),) * 3
        return (0, row.y, 160, row.y + 30)

    deps = SimpleNamespace(
        ttk=SimpleNamespace(), tk=SimpleNamespace(TclError=RuntimeError), Image=Image,
        _format_layout_percent=str, _review_crop_context=context, _review_line_box=box,
        sync_review_entry_classification=lambda *_: None, normalize_page_rgb=normalize_page_rgb,
        review_auto_fit_zoom=review_auto_fit_zoom if auto else (lambda width, area, ratio: area * ratio / width),
        replace=replace,
    )
    native_plane = flow.dense_review_gray_source
    native_crop = Image.Image.crop
    native_finish = flow.finish_compact_review_crop

    def stage(image, boxes, **kwargs):
        plane = native_plane(image, boxes, **kwargs)
        assert plane is not None and plane.mode == "L"
        assert len(boxes) == 64
        planes.append(plane)
        return plane

    def crop(image, bounds):
        if planes and image is planes[0]:
            with pytest.raises(ValueError, match="closed"):
                pages[0].getpixel((0, 0))
            result = native_crop(image, bounds)
            strips.append(result)
            if terminal == "cancel":
                flow.retire_review_render(view)
            return result
        return native_crop(image, bounds)

    def finish(crop, *args, **kwargs):
        with pytest.raises(ValueError, match="closed"):
            planes[0].getpixel((0, 0))
        if terminal == "failure":
            raise RuntimeError("injected dense finish failure")
        return native_finish(crop, *args, **kwargs)

    monkeypatch.setattr(flow, "dense_review_gray_source", stage)
    monkeypatch.setattr(Image.Image, "crop", crop)
    monkeypatch.setattr(flow, "finish_compact_review_crop", finish)
    monkeypatch.setattr(flow, "compact_review_crop", lambda *a, **kw: pytest.fail("dense path must not crop RGB strips"))
    flow._request_render_rows(view, deps, focus_index=0)
    assert len(callbacks) == 1
    if terminal == "failure":
        with pytest.raises(RuntimeError, match="injected dense finish failure"):
            callbacks[0]()
    elif terminal == "cancel":
        assert callbacks[0]() is None
        assert len(strips) == 1
    else:
        crops, zoom, witness = callbacks[0]()
        try:
            assert len(crops) == len(rows)
            assert zoom == (review_auto_fit_zoom(160, 80, 0.99) if auto else 0.5)
            assert witness == flow.source_file_digest(path, stamp=flow.source_file_stamp)
            with closing(Image.fromarray(pixels).convert("RGB")) as source:
                for row, actual in zip(rows, crops):
                    with closing(source.crop((0, row.y, 160, row.y + 30))) as original:
                        size = tuple(max(1, round(n * zoom)) for n in original.size)
                        with closing(owner.resize_review_crop(original, size, Image.Resampling.LANCZOS, grayscale=True)) as expected:
                            assert actual.tobytes() == expected.tobytes()
        finally:
            for crop in crops:
                crop.close()
    assert pages and planes and strips
    for image in pages + planes + strips:
        with pytest.raises(ValueError, match="closed"):
            image.getpixel((0, 0))


@pytest.mark.parametrize("boxes,expected", [
    ([(0,0,100,40), (-5,-3,195,30)], 200),
    ([], None),
    ([(0.0,0,100,40)], None),
    ([(0,0,0,40)], None),
    ([(0,0,100,0)], None),
    ([None], None),
])
def test_dense_auto_fit_width_requires_exact_nonempty_crop_geometry(boxes, expected):
    assert owner.dense_review_auto_fit_width(boxes) == expected
