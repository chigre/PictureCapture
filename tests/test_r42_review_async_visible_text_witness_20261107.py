"""R4.2 synthetic async ReviewWindow crop owner: input revision must match crop.

Capture production worker callback without starting a thread or opening a real
image. Source Entry remains unchanged; human Tk text changes before delivery.
No user images, private words, persisted sidecars, or real OCR.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture.ui import review_workspace_workflow as workflow


@dataclass
class Entry:
    word: str = "first"
    x: int = 12
    y: int = 34


@dataclass
class Settings:
    review_zoom_percent: int = 100


class Value:
    def __init__(self, value):
        self.text = value

    def get(self):
        return self.text

    def set(self, value):
        self.text = value


def _case(tmp_path, *, source=None, zoom=1.0, normalizer=None):
    page = tmp_path / "page-01.png"
    if source is None:
        with Image.new("RGB", (12, 12), "red") as default:
            default.save(page)
        source_size = (12, 12)
    else:
        source.save(page)
        source_size = source.size
    row = Entry()
    text = Value(row.word)
    observed, rendered, retried = [], [], []
    parent = SimpleNamespace(
        project=SimpleNamespace(root=page.parent, images=[page]),
        current_page=page, current_index=0, image=object(), settings=Settings(),
        canvas=SimpleNamespace(winfo_width=lambda: 800),
        _ordered_entries_reading_order=lambda: [row],
        _start_ui_worker=lambda key, worker, done, failed: observed.append(
            (key, worker, done, failed)
        ),
    )
    review = SimpleNamespace(
        parent=parent, vars=[text], row_entries=[row], active_index=0,
        _filter_rows_active=False, review_zoom_auto=False, review_zoom=zoom,
        _prefetch_closed=False, _review_render_worker_key="review-render",
        _bound_row_entries=lambda: [row],
        _review_image_area_width=lambda: 700,
        winfo_exists=lambda: True,
        render_rows=lambda **kw: rendered.append(kw),
        _request_render_rows=lambda **kw: retried.append(kw),
        editors=[],
    )
    deps = SimpleNamespace(
        ttk=SimpleNamespace(), tk=SimpleNamespace(TclError=RuntimeError),
        Image=Image,
        _format_layout_percent=lambda value: str(value),
        _review_crop_context=lambda *args: (None, None),
        _review_line_box=lambda *args, **kwargs: (0, 0, *source_size),
        sync_review_entry_classification=lambda _review: None,
        normalize_page_rgb=normalizer or (lambda opened: opened.convert("RGB")),
        review_auto_fit_zoom=lambda *args: 1.0,
        replace=replace,
    )
    workflow._request_render_rows(review, deps, focus_index=0)
    assert len(observed) == 1
    _, worker, done, _ = observed[0]
    payload = worker()
    return review, text, rendered, retried, lambda: done(payload), observed


def test_async_crop_with_changed_live_editor_text_is_rejected_and_requeued(tmp_path):
    _view, text, rendered, retried, deliver, observed = _case(tmp_path)
    text.set("first was revised into a much longer human edit")
    deliver()
    assert rendered == [], "stale crop length was accepted despite changed Tk text"
    assert len(retried) == 1, "new editor revision needs its own crop worker"
    assert text.get() == "first was revised into a much longer human edit"
    assert len(observed) == 1


def test_async_crop_with_unchanged_live_editor_text_is_accepted(tmp_path):
    _view, _text, rendered, retried, deliver, observed = _case(tmp_path)
    assert not rendered
    deliver()
    assert len(observed) == 1
    assert len(rendered) == 1
    assert retried == []


def test_async_crop_rechecks_live_editor_text_after_source_verification(tmp_path):
    _view, text, rendered, retried, deliver, observed = _case(tmp_path)
    assert not rendered
    text.set("new unsaved edit after worker verification")
    deliver()
    assert len(observed) == 1
    assert rendered == []
    assert len(retried) == 1
    assert text.get() == "new unsaved edit after worker verification"



@pytest.mark.parametrize("kind,expected_mode", [
    ("L", "L"), ("gray-RGB", "L"), ("sparse-color", "RGB"), ("tinted", "RGB"),
])
def test_real_review_worker_resizes_only_proven_gray_crop_channels(tmp_path, monkeypatch, kind, expected_mode):
    from picture_capture.preprocess.page_pixels import normalize_page_rgb

    with Image.new("L" if kind == "L" else "RGB", (600, 200),
                   120 if kind == "L" else ((120, 119, 118) if kind == "tinted" else (120, 120, 120))) as source:
        if kind == "sparse-color":
            source.putpixel((17, 19), (10, 50, 90))
        with normalize_page_rgb(source) as normalized:
            with normalized.resize((300, 100), Image.Resampling.LANCZOS) as expected:
                expected_pixels = expected.tobytes()

        original_resize = Image.Image.resize
        seen = []
        def observe(image, *args, **kwargs):
            if image.size == (600, 200):
                seen.append(image.mode)
            return original_resize(image, *args, **kwargs)

        monkeypatch.setattr(Image.Image, "resize", observe)
        if kind == "L":
            monkeypatch.setattr(Image.Image, "getcolors",
                                lambda *_: pytest.fail("known decoder gray does not need a histogram"))
        _, _, rendered, _, deliver, _ = _case(tmp_path, source=source, zoom=0.5,
                                              normalizer=normalize_page_rgb)
        deliver()
        assert seen == [expected_mode]
        assert len(rendered) == 1
        crop = rendered[0]["preloaded_crops"][0]
        try:
            assert crop.mode == "RGB" and crop.size == (300, 100)
            assert crop.tobytes() == expected_pixels
        finally:
            crop.close()
