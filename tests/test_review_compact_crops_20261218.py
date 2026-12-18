"""Compact gray Review strip storage preserves RGB output and ownership."""
from contextlib import closing

import numpy as np
import pytest
from PIL import Image

from picture_capture.ui import rgb_resize as owner


@pytest.mark.parametrize("size", [(1, 1), (43, 19), (87, 43), (141, 91), (43, 91)])
@pytest.mark.parametrize("box", [(0, 0, 87, 43), (-5, -3, 82, 40), (11, 4, 98, 47)])
def test_compact_crop_pixels_match_historical_rgb(size, box):
    pixels = np.random.default_rng(541).integers(0, 256, (61, 110), dtype=np.uint8)
    with closing(Image.fromarray(pixels)) as mono, closing(mono.convert("RGB")) as source:
        with closing(source.crop(box)) as strip:
            with closing(owner.compact_review_crop(strip, grayscale=True, zoom=0.5)) as compact:
                assert compact.mode == "L" and compact.size == strip.size
                with closing(owner.resize_review_crop(strip, size, Image.Resampling.LANCZOS, grayscale=True)) as expected:
                    with closing(owner.finish_compact_review_crop(compact, size, Image.Resampling.LANCZOS)) as actual:
                        assert actual.mode == "RGB" and actual.size == size
                        assert actual.tobytes() == expected.tobytes()
                assert compact.getpixel((0, 0)) == strip.getpixel((0, 0))[0]


@pytest.mark.parametrize("grayscale,zoom,auto_width,compact", [
    (False, 0.5, None, False), (True, 1, None, False), (True, 2, None, False),
    (True, 0.999, None, False), (True, 0.5, None, True),
    (True, 1, 40, True), (True, 1, 80, False), (True, 1, 120, False),
])
def test_compact_only_with_gray_proof_and_likely_reduction(grayscale, zoom, auto_width, compact):
    with closing(Image.new("RGB", (80, 40), "white")) as source:
        if not grayscale:
            source.putpixel((1, 1), (0, 1, 0))
        staged = owner.compact_review_crop(source, grayscale=grayscale, zoom=zoom, auto_width=auto_width)
        try:
            assert (staged is not source) is compact
            assert staged.mode == ("L" if compact else "RGB")
        finally:
            if staged is not source:
                staged.close()
        assert source.getpixel((0, 0)) == (255, 255, 255)


def test_compact_finish_releases_private_resize_when_conversion_fails(monkeypatch):
    with closing(Image.new("L", (80, 40), 123)) as source:
        actual_resize = Image.Image.resize
        owned = []
        def resize(image, *args, **kwargs):
            result = actual_resize(image, *args, **kwargs)
            owned.append(result)
            return result
        def fail(*args, **kwargs):
            raise RuntimeError("conversion failure")
        monkeypatch.setattr(Image.Image, "resize", resize)
        monkeypatch.setattr(Image.Image, "convert", fail)
        with pytest.raises(RuntimeError, match="conversion failure"):
            owner.finish_compact_review_crop(source, (40, 20), Image.Resampling.LANCZOS)
        assert len(owned) == 1
        with pytest.raises(ValueError, match="closed"):
            owned[0].getpixel((0, 0))
        assert source.getpixel((0, 0)) == 123


def test_compact_upscale_failure_releases_private_rgb(monkeypatch):
    with closing(Image.new("L", (80, 40), 123)) as source:
        seen = []
        def fail(rgb, *args, **kwargs):
            assert rgb.mode == "RGB"
            seen.append(rgb)
            raise RuntimeError("resize failure")
        with pytest.raises(RuntimeError, match="resize failure"):
            owner.finish_compact_review_crop(source, (160, 80), Image.Resampling.LANCZOS, resize=fail)
        assert len(seen) == 1
        with pytest.raises(ValueError, match="closed"):
            seen[0].getpixel((0, 0))
        assert source.getpixel((0, 0)) == 123


@pytest.mark.parametrize("auto_zoom,terminal", [(False, "success"), (True, "success"),
                                                (True, "cancel"), (False, "failure")])
def test_native_worker_compact_lifetime(tmp_path, monkeypatch, auto_zoom, terminal):
    from dataclasses import dataclass, replace
    from types import SimpleNamespace
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    from picture_capture.ui import review_workspace_workflow as flow

    @dataclass
    class Row:
        x: int = 0
        y: int = 0
        word: str = "字"

    @dataclass
    class Settings:
        review_zoom_percent: float = 50

    page = tmp_path / "gray.png"
    pixels = np.random.default_rng(31).integers(0, 256, (110, 180), dtype=np.uint8)
    with closing(Image.fromarray(pixels)) as source:
        source.save(page)
    rows = [Row(y=10), Row(y=30), Row(y=60)]
    boxes = [(0, row.y, 160, row.y + 30) for row in rows]
    callbacks, full_pages, rgb_strips, compact_strips = [], [], [], []
    parent = SimpleNamespace(project=object(), current_page=page, current_index=0, image=object(),
                             settings=Settings(), canvas=SimpleNamespace(winfo_width=lambda: 800),
                             _ordered_entries_reading_order=lambda: rows,
                             _start_ui_worker=lambda key, work, done, fail: callbacks.append(work))
    view = SimpleNamespace(parent=parent, vars=[], active_index=0, _filter_rows_active=False,
                           review_zoom_auto=auto_zoom, review_zoom=0.5, _prefetch_closed=False,
                           _review_render_worker_key="compact", _bound_row_entries=lambda: [],
                           _review_image_area_width=lambda: 80)
    def context(image, *args):
        full_pages.append(image)
        return None, None
    def box(row, *args, **kwargs):
        return (0, row.y, 160, row.y + 30)
    deps = SimpleNamespace(ttk=SimpleNamespace(), tk=SimpleNamespace(TclError=RuntimeError), Image=Image,
                           _format_layout_percent=str, _review_crop_context=context, _review_line_box=box,
                           sync_review_entry_classification=lambda *_: None, normalize_page_rgb=normalize_page_rgb,
                           review_auto_fit_zoom=lambda width, area, ratio: area * ratio / width, replace=replace)
    native_compact, native_finish = flow.compact_review_crop, flow.finish_compact_review_crop
    def stage(crop, **kwargs):
        result = native_compact(crop, **kwargs)
        assert crop.mode == "RGB" and result.mode == "L"
        rgb_strips.append(crop)
        compact_strips.append(result)
        if terminal == "cancel":
            flow.retire_review_render(view)
        return result
    def finish(crop, *args, **kwargs):
        assert crop.mode == "L"
        for image in full_pages + rgb_strips:
            with pytest.raises(ValueError, match="closed"):
                image.getpixel((0, 0))
        if terminal == "failure":
            raise RuntimeError("injected compact finish failure")
        return native_finish(crop, *args, **kwargs)
    monkeypatch.setattr(flow, "compact_review_crop", stage)
    monkeypatch.setattr(flow, "finish_compact_review_crop", finish)
    flow._request_render_rows(view, deps, focus_index=0)
    assert len(callbacks) == 1
    if terminal == "failure":
        with pytest.raises(RuntimeError, match="injected compact finish failure"):
            callbacks[0]()
    else:
        result = callbacks[0]()
        if terminal == "cancel":
            assert result is None and len(compact_strips) == 1
        else:
            crops, zoom, witness = result
            try:
                assert len(crops) == len(rows) and len(compact_strips) == len(rows)
                assert witness == flow.source_file_digest(page, stamp=flow.source_file_stamp)
                with closing(Image.fromarray(pixels).convert("RGB")) as source:
                    for crop, bounds in zip(crops, boxes):
                        with closing(source.crop(bounds)) as old:
                            size = (max(1, round(old.width * zoom)), max(1, round(old.height * zoom)))
                            with closing(owner.resize_review_crop(old, size, Image.Resampling.LANCZOS, grayscale=True)) as expected:
                                assert crop.mode == "RGB" and crop.tobytes() == expected.tobytes()
            finally:
                for crop in crops:
                    crop.close()
    assert full_pages and rgb_strips and compact_strips
    for image in full_pages + rgb_strips + compact_strips:
        with pytest.raises(ValueError, match="closed"):
            image.getpixel((0, 0))
