"""Review highlights reuse only constant-colour pixels of the same size."""
from types import SimpleNamespace
import tkinter as tk

from PIL import Image
from picture_capture.ui.main_canvas_render_workflow import _draw_review_entry_highlight


class Photo:
    def __init__(self, image):
        self.size = image.size
        self.pixel = image.getpixel((0, 0))

    def width(self):
        return self.size[0]

    def height(self):
        return self.size[1]


def fixture():
    photos = []
    drawn = []
    deleted = []
    raised = []
    entries = [SimpleNamespace(x=10, y=20), SimpleNamespace(x=50, y=60)]
    size = [30, 8]

    def make_photo(image):
        photo = Photo(image)
        photos.append(photo)
        return photo

    canvas = SimpleNamespace(
        delete=deleted.append, winfo_width=lambda: 800,
        create_image=lambda *xy, **kw: drawn.append((xy, kw)) or len(drawn),
        tag_raise=lambda *args: raised.append(args),
    )
    owner = SimpleNamespace(
        canvas=canvas, image=object(), settings=object(), current_index=0,
        view_scale=1, _review_entry_highlight_photo=None,
        _review_entry_highlight_target=(0, 10, 20),
        _ordered_entries_reading_order=lambda: entries,
        _get_cached_display_geometry=lambda: object(),
    )
    deps = SimpleNamespace(
        tk=tk, Image=Image, ImageTk=SimpleNamespace(PhotoImage=make_photo),
        _review_crop_settings=lambda *_args: object(),
        _review_line_box=lambda e, *_args: (e.x, e.y, e.x + size[0], e.y + size[1]),
    )
    return owner, deps, photos, drawn, deleted, raised, size


def test_same_size_reuses_pixels_and_updates_position_and_layer():
    owner, deps, photos, drawn, deleted, raised, _size = fixture()
    _draw_review_entry_highlight(owner, deps)
    original = owner._review_entry_highlight_photo
    owner._review_entry_highlight_target = (0, 50, 60)
    for _ in range(100):
        _draw_review_entry_highlight(owner, deps)
    assert len(photos) == 1
    assert original.pixel == (255, 238, 128, 92)
    assert drawn[-1][0] == (50, 60)
    assert drawn[-1][1]["image"] is original
    assert drawn[-1][1]["tags"] == ("proofread-entry-highlight",)
    assert deleted[-1] == "proofread-entry-highlight"
    assert raised[-1] == (101, "page")


def test_resize_replaces_photo_and_invalid_target_releases_owner():
    owner, deps, photos, drawn, _deleted, _raised, size = fixture()
    _draw_review_entry_highlight(owner, deps)
    original = owner._review_entry_highlight_photo
    size[0] = 31
    _draw_review_entry_highlight(owner, deps)
    assert len(photos) == 2
    assert owner._review_entry_highlight_photo is not original
    assert owner._review_entry_highlight_photo.size == (31, 8)
    owner.view_scale = 2
    _draw_review_entry_highlight(owner, deps)
    assert owner._review_entry_highlight_photo.size == (62, 16)
    owner._review_entry_highlight_target = (1, 10, 20)
    _draw_review_entry_highlight(owner, deps)
    assert owner._review_entry_highlight_photo is None
    assert len(drawn) == 3


def test_stale_native_photo_is_recreated():
    owner, deps, photos, _drawn, _deleted, _raised, _size = fixture()
    def stale():
        raise tk.TclError("image no longer exists")
    owner._review_entry_highlight_photo = SimpleNamespace(width=stale)
    _draw_review_entry_highlight(owner, deps)
    assert owner._review_entry_highlight_photo is photos[0]


def test_photo_without_dimensions_is_recreated():
    owner, deps, photos, drawn, _deleted, _raised, _size = fixture()
    owner._review_entry_highlight_photo = object()
    _draw_review_entry_highlight(owner, deps)
    assert owner._review_entry_highlight_photo is photos[0]
    assert drawn[-1][1]["image"] is photos[0]
