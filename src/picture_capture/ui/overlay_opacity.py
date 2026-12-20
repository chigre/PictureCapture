from __future__ import annotations

"""Static display-opacity helpers for column guides and headword marker lines.

Line opacity is presentation-only. AppSettings owns the persisted percentages;
this module owns rendering and the small quick-control constructor. No class or
module is patched at import/startup time.
"""

import math
from contextlib import contextmanager
from contextvars import ContextVar
import tkinter as tk
from tkinter import ttk
from typing import Any, Iterable

from PIL import Image, ImageColor, ImageDraw, ImageTk

from .overlay_line_anchor import one_sided_line_coordinates


DEFAULT_DISPLAY_OPACITY = 40.0
_REDRAW_PHOTO_REUSE_BYTES = 2 * 1024 * 1024
_previous_line_photos = ContextVar("previous_line_photos", default=None)


def normalize_opacity(value: object, default: float = DEFAULT_DISPLAY_OPACITY) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(default)
    if not math.isfinite(number):
        number = float(default)
    return max(0.0, min(100.0, number))


def flatten_coordinates(values: tuple[Any, ...]) -> list[float]:
    if len(values) == 1 and isinstance(values[0], (list, tuple)):
        values = tuple(values[0])
    coords: list[float] = []
    for value in values:
        try:
            coords.append(float(value))
        except (TypeError, ValueError):
            return []
    return coords


def _smooth_points(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(points) < 3:
        return points
    current = list(points)
    for _ in range(2):
        output = [current[0]]
        for first, second in zip(current, current[1:]):
            q = (
                0.75 * first[0] + 0.25 * second[0],
                0.75 * first[1] + 0.25 * second[1],
            )
            r = (
                0.25 * first[0] + 0.75 * second[0],
                0.25 * first[1] + 0.75 * second[1],
            )
            output.extend((q, r))
        output.append(current[-1])
        current = output
    return current


def render_supersampled_rgba(size, draw_shape, *, draw_factory):
    """Own a 2x RGBA drawing surface; return only its antialiased result."""
    width, height = size
    supersampled = Image.new("RGBA", (width * 2, height * 2), (0, 0, 0, 0))
    try:
        draw = draw_factory(supersampled)
        try:
            draw_shape(draw)
        finally:
            # ImageDraw retains the native pixel core independently.
            del draw
        return supersampled.resize(size, Image.Resampling.LANCZOS)
    finally:
        supersampled.close()


def photo_from_owned_overlay(overlay, *, photo_factory):
    """Transfer private overlay pixels to Tk, including failed-copy cleanup."""
    try:
        return photo_factory(overlay)
    finally:
        overlay.close()


def render_alpha_line_overlay(
    coordinates: Iterable[float],
    *,
    color: str,
    width: float,
    opacity: float,
    smooth: bool = False,
) -> tuple[Image.Image, int, int]:
    """Return a tightly bounded RGBA line image and its Canvas top-left."""
    values = [float(value) for value in coordinates]
    if len(values) < 4 or len(values) % 2:
        raise ValueError("line coordinates must contain at least two XY points")
    points = list(zip(values[0::2], values[1::2]))
    if smooth:
        points = _smooth_points(points)

    line_width = max(1, int(round(float(width or 1.0))))
    pad = max(3, int(math.ceil(line_width / 2.0)) + 2)
    min_x = math.floor(min(point[0] for point in points)) - pad
    min_y = math.floor(min(point[1] for point in points)) - pad
    max_x = math.ceil(max(point[0] for point in points)) + pad
    max_y = math.ceil(max(point[1] for point in points)) + pad
    image_width = max(1, int(max_x - min_x + 1))
    image_height = max(1, int(max_y - min_y + 1))

    rgb = ImageColor.getrgb(str(color or "#000000"))[:3]
    alpha = round(normalize_opacity(opacity) * 255.0 / 100.0)
    aa = 2
    shifted = [((x - min_x) * aa, (y - min_y) * aa) for x, y in points]
    overlay = render_supersampled_rgba(
        (image_width, image_height),
        lambda draw: draw.line(
            shifted,
            fill=(rgb[0], rgb[1], rgb[2], alpha),
            width=max(1, line_width * aa),
            joint="curve",
        ),
        draw_factory=ImageDraw.Draw,
    )
    return overlay, int(min_x), int(min_y)


_NATIVE_RENDER_ALPHA_LINE_OVERLAY = render_alpha_line_overlay
_NATIVE_DRAW_FACTORY = ImageDraw.Draw
_NATIVE_DRAW_LINE = ImageDraw.ImageDraw.line


def _straight_line_photo_key(coordinates, *, color, width, opacity):
    """Exact local raster geometry for a two-point, unsmoothed line."""
    if len(coordinates) != 4:
        return None
    x0, y0, x1, y1 = coordinates
    line_width = max(1, int(round(float(width or 1.0))))
    pad = max(3, int(math.ceil(line_width / 2.0)) + 2)
    left = math.floor(min(x0, x1)) - pad
    top = math.floor(min(y0, y1)) - pad
    size = (math.ceil(max(x0, x1)) + pad - left + 1,
            math.ceil(max(y0, y1)) + pad - top + 1)
    # Preserve exact output dimensions and local supersampled geometry.
    shifted = ((x0 - left) * 2, (y0 - top) * 2,
               (x1 - left) * 2, (y1 - top) * 2)
    if ((x0 == x1 or y0 == y1)
            and render_alpha_line_overlay is _NATIVE_RENDER_ALPHA_LINE_OVERLAY
            and ImageDraw.Draw is _NATIVE_DRAW_FACTORY
            and ImageDraw.ImageDraw.line is _NATIVE_DRAW_LINE
            and all(0 <= value < 2**31 for value in shifted)):
        # Pillow's native two-point line truncates nonnegative coordinates
        # to integer supersample pixels. Distinct subpixel translations
        # sharing those endpoints and bounds have identical RGBA rasters.
        # Other geometries and alternate rendering providers keep the
        # original float witness. Separate key namespaces for both paths.
        shifted = ("native-axis", *(int(value) for value in shifted))
    key = (size, shifted, line_width, color, opacity)
    return key, left, top


@contextmanager
def reuse_alpha_line_photos_for_redraw(owner, *, clear):
    """Borrow exact raster matches only within one synchronous full redraw.

    The old live item map is still cleared by its original owner. Only a
    bounded set of photos from that map survives while rebuilding. Never
    retain previous-page pixels in a persistent second cache.
    """
    previous = {}
    canvas = getattr(owner, "canvas", None)
    if clear is clear_alpha_line_photos and canvas is not None:
        index = vars(owner).get("_pc_alpha_line_photo_index", {})
        photos = vars(owner).get("_pc_alpha_line_photos", {})
        budget = _REDRAW_PHOTO_REUSE_BYTES
        for key, item in index.items():
            if key[0] != id(canvas):
                continue
            size = key[1][0]
            cost = 4 * size[0] * size[1]
            photo = photos.get(item)
            if photo is not None and 0 < cost <= budget:
                previous[key] = photo
                budget -= cost
    token = _previous_line_photos.set((owner, canvas, previous))
    try:
        yield
    finally:
        _previous_line_photos.reset(token)


def create_alpha_canvas_line(
    owner: Any,
    coordinates: tuple[Any, ...] | list[Any],
    *,
    fill: str,
    width: float,
    opacity: float,
    smooth: bool = False,
    tags: Any | None = None,
    state: str | None = None,
) -> int:
    """Draw one anchored line directly, using Canvas or Pillow by opacity."""
    growth = "right" if bool(smooth) else "down"
    shifted = one_sided_line_coordinates(
        tuple(coordinates),
        width=float(width or 1.0),
        growth=growth,
    )
    options: dict[str, Any] = {
        "fill": fill,
        "width": width,
    }
    if smooth:
        options["smooth"] = True
    if tags is not None:
        options["tags"] = tags
    if state is not None:
        options["state"] = state

    normalized = normalize_opacity(opacity)
    if normalized >= 100.0:
        return int(owner.canvas.create_line(*shifted, **options))
    if normalized <= 0.0:
        hidden = dict(options)
        hidden["state"] = "hidden"
        return int(owner.canvas.create_line(*shifted, **hidden))

    flattened = flatten_coordinates(tuple(shifted))
    if len(flattened) < 4:
        return int(owner.canvas.create_line(*shifted, **options))

    color = str(fill or "#000000")
    raster = None if smooth else _straight_line_photo_key(
        flattened, color=color, width=width, opacity=normalized,
    )
    photo = None
    if raster is not None:
        key, left, top = raster
        key = (id(owner.canvas), key)
        index = owner.__dict__.get("_pc_alpha_line_photo_index", {})
        photos = owner.__dict__.get("_pc_alpha_line_photos", {})
        photo = photos.get(index.get(key))
        if photo is None:
            previous = _previous_line_photos.get()
            if previous is not None and previous[0] is owner and previous[1] is owner.canvas:
                photo = previous[2].get(key)
    if photo is None:
        overlay, left, top = render_alpha_line_overlay(
            flattened, color=color, width=float(width or 1.0),
            opacity=normalized, smooth=bool(smooth),
        )
        photo = photo_from_owned_overlay(overlay, photo_factory=ImageTk.PhotoImage)
    image_options: dict[str, Any] = {"anchor": "nw", "image": photo}
    if tags is not None:
        image_options["tags"] = tags
    if state in {"hidden", "disabled", "normal"}:
        image_options["state"] = state
    item = int(owner.canvas.create_image(left, top, **image_options))
    photos = owner.__dict__.setdefault("_pc_alpha_line_photos", {})
    photos[item] = photo
    if raster is not None and (left, top) == raster[1:]:
        # Index only live item IDs, never additional strong photo references.
        index = owner.__dict__.setdefault("_pc_alpha_line_photo_index", {})
        if len(index) < 128 or key in index:
            index[key] = item
    return item


def clear_alpha_line_photos(owner: Any) -> None:
    owner.__dict__["_pc_alpha_line_photos"] = {}
    owner.__dict__["_pc_alpha_line_photo_index"] = {}


def release_alpha_line_photos(owner: Any, item_ids: Iterable[int]) -> None:
    photos = owner.__dict__.get("_pc_alpha_line_photos", {})
    if not isinstance(photos, dict):
        return
    for item in item_ids:
        photos.pop(item, None)
    # Individual edits invalidate the small reuse index, not live photos.
    owner.__dict__.pop("_pc_alpha_line_photo_index", None)


def add_quick_opacity_control(app: Any, row: tk.Misc, *, name: str) -> None:
    """Create one final-position opacity Spinbox during normal app UI build."""
    if name in getattr(app, "quick_vars", {}):
        return
    current = normalize_opacity(getattr(app.settings, name, DEFAULT_DISPLAY_OPACITY))
    rendered = str(round(current))
    variable = tk.StringVar(value=rendered)
    app.quick_vars[name] = variable
    app.quick_field_casts[name] = int
    ttk.Label(row, text="不透明度：").pack(side="left")
    spin = ttk.Spinbox(
        row,
        textvariable=variable,
        from_=0,
        to=100,
        increment=5,
        width=5,
    )
    spin.pack(side="left", padx=(2, 1))
    ttk.Label(row, text="%").pack(side="left", padx=(0, 8))
    variable.trace_add("write", lambda *_args: app._quick_parameter_changed())
    try:
        app._attach_tooltip(
            spin,
            "100%=完全不透明，0%=完全透明；只改变主画布显示，不改变识别、坐标或切图。",
        )
    except Exception:
        pass


def _descendants(root: tk.Misc):
    for child in root.winfo_children():
        yield child
        yield from _descendants(child)


def find_checkbutton(root: tk.Misc, text: str):
    """Compatibility helper retained for the separate illustration-fill seam."""
    for widget in _descendants(root):
        if not isinstance(widget, (ttk.Checkbutton, tk.Checkbutton)):
            continue
        try:
            if str(widget.cget("text") or "") == text:
                return widget
        except tk.TclError:
            continue
    return None


__all__ = [
    "DEFAULT_DISPLAY_OPACITY",
    "add_quick_opacity_control",
    "clear_alpha_line_photos",
    "create_alpha_canvas_line",
    "find_checkbutton",
    "flatten_coordinates",
    "normalize_opacity",
    "release_alpha_line_photos",
    "render_alpha_line_overlay",
]
