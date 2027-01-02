"""Share identical line rasters without sharing Canvas item identities."""
from types import SimpleNamespace

import pytest
from picture_capture.ui import overlay_opacity as owner


class Canvas:
    def __init__(self):
        self.items = {}
        self.counter = 0

    def create_image(self, left, top, **options):
        self.counter += 1
        self.items[self.counter] = (left, top, options)
        return self.counter


def test_shared_raster_and_independent_item_lifetimes(monkeypatch):
    copies = []
    def photo(image):
        result = (image.size, image.tobytes())
        copies.append(result)
        return result
    monkeypatch.setattr(owner.ImageTk, "PhotoImage", photo)
    view = SimpleNamespace(canvas=Canvas())
    def draw(y, **kwargs):
        options = dict(fill="#123456", width=4, opacity=60)
        options.update(kwargs)
        return owner.create_alpha_canvas_line(view, (10.25, y, 90.25, y), **options)
    a = draw(20.25, tags=("a",))
    b = draw(40.25, tags=("b",), state="disabled")
    assert a != b and len(copies) == 1
    assert view._pc_alpha_line_photos[a] is view._pc_alpha_line_photos[b]
    left, top, options = view.canvas.items[a]
    left2, top2, options2 = view.canvas.items[b]
    assert (left2, top2 - top) == (left, 20)
    assert options["tags"] == ("a",) and options2["tags"] == ("b",)
    assert options2["state"] == "disabled"
    # A changed subpixel phase, width, color, opacity or smoothing must not
    # use the earlier raster, even when the Canvas position is similar.
    draw(50.75)
    draw(60.25, width=5)
    draw(70.25, fill="#abcdef")
    draw(80.25, opacity=40)
    draw(90.25, smooth=True)
    assert len(copies) == 6
    owner.release_alpha_line_photos(view, [a])
    assert a not in view._pc_alpha_line_photos and b in view._pc_alpha_line_photos
    c = draw(100.25)
    assert len(copies) == 7 and c in view._pc_alpha_line_photos
    owner.clear_alpha_line_photos(view)
    assert not view._pc_alpha_line_photos and not view._pc_alpha_line_photo_index
    draw(120.25)
    assert len(copies) == 8


@pytest.mark.parametrize("coords", [(3.25, 7.5, 88.5, 9.75), (-14.5, -2.25, 10.75, 90.5),
                                   (88.5, 7.5, 3.25, 7.5)])
def test_shared_raster_matches_independent_render_bytes(monkeypatch, coords):
    monkeypatch.setattr(owner.ImageTk, "PhotoImage", lambda image: (image.size, image.tobytes()))
    view = SimpleNamespace(canvas=Canvas())
    for dx, dy in [(0, 0), (20, 40), (-31, -81), (100, -200)]:
        moved = tuple(v + (dy if i % 2 else dx) for i, v in enumerate(coords))
        item = owner.create_alpha_canvas_line(view, moved, fill="#ab12cd", width=3.5, opacity=42.5)
        shifted = owner.one_sided_line_coordinates(moved, width=3.5, growth="down")
        reference, left, top = owner.render_alpha_line_overlay(shifted, color="#ab12cd", width=3.5, opacity=42.5)
        with reference:
            assert view._pc_alpha_line_photos[item] == (reference.size, reference.tobytes())
        assert view.canvas.items[item][:2] == (left, top)
    assert len({id(photo) for photo in view._pc_alpha_line_photos.values()}) == 1


def test_reuse_index_is_bounded(monkeypatch):
    monkeypatch.setattr(owner.ImageTk, "PhotoImage", lambda image: object())
    view = SimpleNamespace(canvas=Canvas())
    for width in range(1, 151):
        owner.create_alpha_canvas_line(view, (0, 0, width, 0), fill="#123", width=2, opacity=40)
    assert len(view._pc_alpha_line_photos) == 150
    assert len(view._pc_alpha_line_photo_index) == 128
    owner.release_alpha_line_photos(view, list(view._pc_alpha_line_photos))
    assert not view._pc_alpha_line_photos and not getattr(view, "_pc_alpha_line_photo_index", {})
