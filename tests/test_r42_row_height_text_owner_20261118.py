"""R4.2: delayed row-height crop must belong to the exact editor text.

Synthetic only: no Tk root, private page, OCR, PDIC, or filesystem I/O.
"""
from dataclasses import dataclass, replace
from types import SimpleNamespace

import pytest

from picture_capture.ui.review_crop_actions import (
    ReviewCropDeps, _refresh_review_row_crop,
)


@dataclass
class Entry:
    word: str = "甲"
    x: int = 12
    y: int = 34


@dataclass
class Settings:
    review_zoom_percent: int = 100


class Text:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


def _harness(initial):
    entry = Entry()
    text = Text(initial)
    page = object()
    image = object()
    launched = []
    displayed = []
    crop = SimpleNamespace(width=41)
    parent = SimpleNamespace(
        image=image, current_page=page, current_index=0,
        settings=Settings(),
        canvas=SimpleNamespace(winfo_width=lambda: 800),
        _start_ui_worker=lambda key, worker, done: launched.append(done),
    )
    row_picture = SimpleNamespace(
        configure=lambda **kw: displayed.append(kw["image"]),
    )
    review = SimpleNamespace(
        parent=parent, vars=[text], review_zoom=1.0,
        _review_crop_render_generation=0,
        _review_render_worker_key="synthetic-height",
        _review_display_crops=[object()],
        _review_row_pictures=[row_picture],
        _review_crop_single_flags=[False],
        thumbnails=[None], editor_crop_widths=[0],
        active_index=-1, _review_crop_height_jobs={},
        _bound_row_entries=lambda: [entry],
        winfo_exists=lambda: True,
        _ordinary_review_photo=lambda index: "new-photo",
    )
    deps = ReviewCropDeps(
        tk=SimpleNamespace(TclError=RuntimeError),
        Image=SimpleNamespace(), ImageTk=SimpleNamespace(),
        replace=replace, _review_crop_context=lambda *a: None,
        _review_line_box=lambda *a, **kw: None,
        parse_review_crop_multiplier=lambda *a: 2,
        extended_review_crop_box=lambda *a: None,
        _focused_review_is_single_character=lambda value: len(value) == 1,
        themed_display_image=lambda *a: None,
    )
    _refresh_review_row_crop(review, deps, 0)
    assert len(launched) == 1
    return text, launched[0], review, crop, displayed


@pytest.mark.parametrize(
    "before,after",
    [("甲", "乙"), ("甲乙", "丙丁"), ("甲", "甲乙")],
)
def test_stale_editor_text_must_not_publish_row_crop(before, after):
    text, done, review, crop, displayed = _harness(before)
    old = review._review_display_crops[0]
    text.value = after
    done(crop)
    assert review._review_display_crops[0] is old
    assert displayed == []


@pytest.mark.parametrize("word", ["甲", "甲乙"])
def test_unchanged_editor_text_publishes_row_crop(word):
    _, done, review, crop, displayed = _harness(word)
    done(crop)
    assert review._review_display_crops[0] is crop
    assert displayed == ["new-photo"]
    assert review.editor_crop_widths == [41]


@pytest.mark.parametrize("change", ["project", "parent", "variable", "variables",
                                    "picture", "pictures", "crop", "crops", "filter"])
def test_same_text_does_not_transfer_row_height_crop_ownership(change):
    from PIL import Image
    text, done, review, _, displayed = _harness("甲")
    if change == "project":
        review.parent.project = object()
    elif change == "parent":
        review.parent = SimpleNamespace(**vars(review.parent))
    elif change == "variable":
        review.vars[0] = Text("甲")
    elif change == "variables":
        review.vars = list(review.vars)
    elif change == "picture":
        review._review_row_pictures[0] = SimpleNamespace(configure=lambda **kw: displayed.append(kw))
    elif change == "pictures":
        review._review_row_pictures = list(review._review_row_pictures)
    elif change == "crop":
        review._review_display_crops[0] = object()
    elif change == "crops":
        review._review_display_crops = list(review._review_display_crops)
    else:
        review._filter_rows_active = True
    old = review._review_display_crops[0]
    crop = Image.new("RGB", (12, 16), "red")
    try:
        done(crop)
        assert review._review_display_crops[0] is old
        assert not displayed
        with pytest.raises(ValueError, match="closed"):
            crop.getpixel((0, 0))
    finally:
        crop.close()


def test_failed_height_photo_factory_keeps_old_crop():
    from PIL import Image
    _, done, review, _, displayed = _harness("甲")
    old = review._review_display_crops[0]
    def fail(_):
        raise RuntimeError("synthetic Tk failure")
    review._ordinary_review_photo = fail
    crop = Image.new("RGB", (12, 16), "red")
    try:
        done(crop)
        assert review._review_display_crops[0] is old
        assert not displayed
        assert review._review_crop_single_flags == [False]
        with pytest.raises(ValueError, match="closed"):
            crop.getpixel((0, 0))
    finally:
        crop.close()


@pytest.mark.parametrize("axis", ["x", "y"])
def test_moved_marker_rejects_row_crop_even_with_same_text(axis):
    from PIL import Image
    _, done, review, _, displayed = _harness("甲")
    entry = review._bound_row_entries()[0]
    setattr(entry, axis, getattr(entry, axis) + 1)
    previous = review._review_display_crops[0]
    with Image.new("RGB", (12, 16), "red") as crop:
        done(crop)
        assert review._review_display_crops[0] is previous
        assert not displayed
        with pytest.raises(ValueError, match="closed"):
            crop.getpixel((0, 0))


def test_duplicate_height_completion_preserves_adopted_pixels():
    from PIL import Image
    _, done, review, _, displayed = _harness("甲")
    first = Image.new("RGB", (12, 16), "red")
    late = Image.new("RGB", (12, 16), "blue")
    try:
        done(first)
        done(first)
        done(late)
        assert review._review_display_crops[0] is first
        assert displayed == ["new-photo"]
        assert first.getpixel((0, 0)) == (255, 0, 0)
        with pytest.raises(ValueError, match="closed"):
            late.getpixel((0, 0))
    finally:
        first.close()
        late.close()


def test_failed_height_widget_configuration_preserves_original_crop_and_flags():
    from PIL import Image
    _, done, review, _, displayed = _harness("甲")
    old = review._review_display_crops[0]
    def fail(**kw):
        raise RuntimeError("synthetic widget rejection")
    review._review_row_pictures[0].configure = fail
    crop = Image.new("RGB", (12, 16), "red")
    try:
        done(crop)
        assert review._review_display_crops[0] is old
        assert review._review_crop_single_flags == [False]
        assert review.thumbnails == [None]
        assert not displayed
        with pytest.raises(ValueError, match="closed"):
            crop.getpixel((0, 0))
    finally:
        crop.close()
