"""Physical ReviewWindow crop workflow owner.

No import of the heavyweight app module; original Tk callback signatures remain.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from PIL import Image as _PillowImage, ImageTk as _PillowImageTk
from contextlib import closing
from .appearance import (
    themed_display_image as _native_themed_display_image,
    _dark_grayscale_display_image, normalize_appearance_mode,
)
from .review_trace_lifecycle import review_delivery_proves_gray
from .rgb_resize import resize_review_crop

_NATIVE_PHOTO = _PillowImageTk.PhotoImage

if TYPE_CHECKING:
    from PIL import ImageTk


@dataclass(frozen=True)
class ReviewCropDeps:
    """Original module bindings captured fresh on dispatch."""
    tk: object
    Image: object
    ImageTk: object
    replace: object
    _review_crop_context: object
    _review_line_box: object
    parse_review_crop_multiplier: object
    extended_review_crop_box: object
    _focused_review_is_single_character: object
    themed_display_image: object

def _update_active_crop_preview(self, deps: ReviewCropDeps, index: int) -> None:
    """Expand the active preview downward from its ordinary crop's top Y."""
    tk = deps.tk
    Image = deps.Image
    ImageTk = deps.ImageTk
    _review_crop_context = deps._review_crop_context
    _review_line_box = deps._review_line_box
    parse_review_crop_multiplier = deps.parse_review_crop_multiplier
    extended_review_crop_box = deps.extended_review_crop_box
    themed_display_image = deps.themed_display_image
    if not (0 <= index < len(self._review_display_crops)):
        self.active_crop_photo = None
        self.active_crop_label.configure(image="")
        return
    crop = self._review_display_crops[index]
    row_entries = self._bound_row_entries()
    if index >= len(row_entries) or self.parent.image is None:
        return
    owned = []
    try:
        entry = row_entries[index]
        # Match the source box calculation used by the inline-crop worker:
        # effective page Profile settings and page-specific geometry.
        crop_settings, geometry = _review_crop_context(
            self.parent.image, self.parent.settings,
            self.parent.canvas.winfo_width(), self.parent.current_index,
        )
        ordinary_box = _review_line_box(
            entry, geometry, self.parent.image, crop_settings,
            editor_text=self.vars[index].get(),
        )
        multiplier = parse_review_crop_multiplier(
            getattr(self.parent.settings, "review_extended_crop_height_multiplier", 2.5)
        )
        extended_box = extended_review_crop_box(
            ordinary_box, self.parent.image.height, multiplier,
        )
        extended = self.parent.image.crop(extended_box)
        owned.append(extended)
        if extended.mode != "RGB":
            extended = extended.convert("RGB")
            owned.append(extended)
        # At the bottom of the page, pad below rather than stretching
        # the clipped text to the expected larger preview height.
        source_height = max(1, ordinary_box[3] - ordinary_box[1])
        expected_height = max(1, round(source_height * multiplier))
        if extended.height < expected_height:
            padded = Image.new("RGB", (extended.width, expected_height), "white")
            owned.append(padded)
            padded.paste(extended, (0, 0))
            extended = padded
        current_zoom = max(0.01, float(self.review_zoom))
        if self._active_crop_fixed_size is None:
            self._active_crop_fixed_size = (
                crop.width, max(1, round(multiplier * crop.height)),
            )
            self._active_crop_fixed_zoom = current_zoom
        else:
            from ..proofreading.crop_extension import resize_fixed_review_preview
            self._active_crop_fixed_size = resize_fixed_review_preview(
                self._active_crop_fixed_size,
                getattr(self, "_active_crop_fixed_zoom", None),
                current_zoom,
            )
            self._active_crop_fixed_zoom = current_zoom
        preview = resize_review_crop(extended, self._active_crop_fixed_size, Image.Resampling.LANCZOS)
        owned.append(preview)
        themed = themed_display_image(preview, self.parent.appearance_mode)
        owned.append(themed)
        self.active_crop_photo = ImageTk.PhotoImage(themed)
        self.active_crop_label.configure(image=self.active_crop_photo)
        self.active_crop_host.configure(height=self._active_crop_fixed_size[1] + 14)
    except (ValueError, tk.TclError, AttributeError):
        return
    finally:
        for temporary in {id(im): im for im in owned
                          if isinstance(im, _PillowImage.Image)
                          and im is not crop and im is not self.parent.image}.values():
            temporary.close()


def _schedule_review_crop_height_update(self, deps: ReviewCropDeps, index: int) -> None:
    """Debounce editor text-length transitions without rebuilding/focusing rows."""
    tk = deps.tk
    _focused_review_is_single_character = deps._focused_review_is_single_character
    flags = getattr(self, "_review_crop_single_flags", [])
    if not (0 <= index < len(flags) and index < len(self.vars)):
        return
    jobs = getattr(self, "_review_crop_height_jobs", {})
    prior = jobs.pop(index, None)
    if prior is not None:
        try:
            self.after_cancel(prior)
        except tk.TclError:
            pass
    if _focused_review_is_single_character(self.vars[index].get()) == flags[index]:
        return
    variables = self.vars
    variable = variables[index]
    generation = getattr(self, "_review_crop_render_generation", 0)

    def refresh(i=index):
        # A canceled timer may already be queued for delivery. Do not let it
        # consume the newer job at the same numeric row or recrop a new editor.
        if (getattr(self, "_review_crop_height_jobs", None) is not jobs
                or jobs.get(i) != job):
            return
        jobs.pop(i, None)
        if (getattr(self, "_review_crop_render_generation", 0) != generation
                or getattr(self, "_filter_rows_active", False)
                or self.vars is not variables or i >= len(variables)
                or variables[i] is not variable):
            return
        current_flags = getattr(self, "_review_crop_single_flags", ())
        if (i >= len(current_flags)
                or _focused_review_is_single_character(variable.get()) == current_flags[i]):
            return
        self._refresh_review_row_crop(i)

    job = self.after(120, refresh)
    jobs[index] = job
    self._review_crop_height_jobs = jobs


def _refresh_review_row_crop(self, deps: ReviewCropDeps, index: int) -> None:
    """Re-crop only the changed editor row, with all PIL work off Tk."""
    tk = deps.tk
    Image = deps.Image
    replace = deps.replace
    _review_crop_context = deps._review_crop_context
    _review_line_box = deps._review_line_box
    _focused_review_is_single_character = deps._focused_review_is_single_character
    getattr(self, "_review_crop_height_jobs", {}).pop(index, None)
    rows = self._bound_row_entries()
    if not (0 <= index < len(rows) and index < len(self.vars)
            and index < len(self._review_display_crops)
            and index < len(self._review_row_pictures)):
        return
    parent = self.parent
    project = getattr(parent, "project", None)
    variables = self.vars
    variable = variables[index]
    display_crops = self._review_display_crops
    previous_crop = display_crops[index]
    pictures = self._review_row_pictures
    picture = pictures[index]
    image, page = parent.image, parent.current_page
    if image is None or page is None:
        return
    entry = rows[index]
    text = variable.get()
    single = _focused_review_is_single_character(text)
    settings = replace(self.parent.settings)
    viewer_width = max(1, int(self.parent.canvas.winfo_width()))
    page_index = int(self.parent.current_index)
    zoom = max(0.01, float(self.review_zoom))
    generation = getattr(self, "_review_crop_render_generation", 0)
    snapshot = replace(entry)

    def worker():
        crop_settings, geometry = _review_crop_context(
            image, settings, viewer_width, page_index,
        )
        box = _review_line_box(
            snapshot, geometry, image, crop_settings, editor_text=text,
        )
        raw = image.crop(box)
        crop = raw
        output = None
        try:
            if raw.mode != "RGB":
                crop = raw.convert("RGB")
            size = (max(1, round(crop.width * zoom)),
                    max(1, round(crop.height * zoom)))
            output = crop if crop.size == size else resize_review_crop(crop, size, Image.Resampling.LANCZOS)
            return output
        finally:
            for temporary in {id(im): im for im in (raw, crop)
                              if isinstance(im, _PillowImage.Image)
                              and im is not output and im is not image}.values():
                temporary.close()

    terminal_claimed = False
    terminal_crop = None

    def done(crop):
        nonlocal terminal_claimed, terminal_crop
        if terminal_claimed:
            # Alternate dispatchers may repeat a terminal notification.
            # The first crop may now belong to a visible row; never close it
            # on a duplicate. A different late result remains private.
            if crop is not terminal_crop and isinstance(crop, _PillowImage.Image):
                crop.close()
            return
        terminal_claimed = True
        terminal_crop = crop
        adopted = False
        try:
            if (not self.winfo_exists() or self.parent is not parent
                    or getattr(parent, "project", None) is not project
                    or getattr(self, "_filter_rows_active", False)
                    or self.parent.current_page != page
                    or self.parent.image is not image
                    or getattr(self, "_review_crop_render_generation", 0) != generation
                    or self.parent.current_index != page_index
                    or self.parent.settings != settings
                    or self.review_zoom != zoom
                    or self.vars is not variables or index >= len(variables)
                    or variables[index] is not variable
                    or self._review_display_crops is not display_crops
                    or index >= len(display_crops) or display_crops[index] is not previous_crop
                    or self._review_row_pictures is not pictures
                    or index >= len(pictures) or pictures[index] is not picture
                    or index >= len(self._bound_row_entries())
                    or self._bound_row_entries()[index] is not entry
                    or getattr(entry, "x", None) != getattr(snapshot, "x", None)
                    or getattr(entry, "y", None) != getattr(snapshot, "y", None)
                    or variable.get() != text):
                return
            display_crops[index] = crop
            try:
                photo = self._ordinary_review_photo(index)
                picture.configure(image=photo)
            except BaseException:
                # Keep the previous crop on a failed photo/widget update.
                # Restore only our staged slot, never a replacement row.
                if (self._review_display_crops is display_crops
                        and index < len(display_crops) and display_crops[index] is crop):
                    display_crops[index] = previous_crop
                raise
            adopted = True
            self.thumbnails[index] = photo
            self.editor_crop_widths[index] = crop.width
            self._review_crop_single_flags[index] = single
            if index == self.active_index:
                self._active_crop_fixed_size = None
                self._update_active_crop_preview(index)
        except (AttributeError, IndexError, tk.TclError):
            return
        finally:
            if not adopted and isinstance(crop, _PillowImage.Image):
                crop.close()

    self.parent._start_ui_worker(
        f"{self._review_render_worker_key}-height-{index}",
        worker, done,
    )


def _ordinary_review_photo(self, deps: ReviewCropDeps, index: int) -> ImageTk.PhotoImage:
    """Build the ordinary single-line crop for each review editor row."""
    ImageTk = deps.ImageTk
    themed_display_image = deps.themed_display_image
    crop = self._review_display_crops[index]
    mode = self.parent.appearance_mode
    if (themed_display_image is _native_themed_display_image
            and ImageTk is _PillowImageTk and ImageTk.PhotoImage is _NATIVE_PHOTO
            and normalize_appearance_mode(mode) == "dark"
            and review_delivery_proves_gray(self, index, crop)):
        # The owned gray-source crop is already canonical RGB. Skip the
        # HSV split/composite/merge and the redundant per-strip gray proof.
        with closing(crop.getchannel("R")) as gray, closing(_dark_grayscale_display_image(gray)) as themed:
            return ImageTk.PhotoImage(themed)
    themed = themed_display_image(crop, self.parent.appearance_mode)
    try:
        return ImageTk.PhotoImage(themed)
    finally:
        if themed is not crop and isinstance(themed, _PillowImage.Image):
            themed.close()

