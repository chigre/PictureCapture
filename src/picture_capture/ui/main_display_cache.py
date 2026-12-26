"""Main canvas display image and per-page Profile geometry cache owner.

No OCR/PDIC writes or Tk widget creation are performed by this module.
Call-time dependencies preserve historical app monkeypatch hooks.
"""
from __future__ import annotations
from contextlib import closing
from typing import Any, TYPE_CHECKING

from ..profile.semantics import geometry_analysis_image
from ..processing import derive_geometry as _canonical_derive_geometry

from .rgb_resize import resize_rgb_channels
from .page_load_payload import prepare_page_display
from .appearance import (
    themed_display_image as _canonical_themed_display_image,
    normalize_appearance_mode,
    _dark_grayscale_display_image,
)
from .overlay_layout_helpers import (
    binary_preview_image as _canonical_binary_preview_image,
    _resized_binary_preview_image,
    _resized_binary_preview_mask,
)

if TYPE_CHECKING:
    from PIL import ImageTk
    from ..models import AppSettings

def _get_cached_display_photo(self, size: tuple[int, int], *, deps: dict[str, Any]) -> ImageTk.PhotoImage:
    """Return the resized page image for the current page/zoom.

    The page background is display-only.  OCR always receives ``self.image``
    in original-page pixels, so reusing this PhotoImage cannot alter OCR or
    separator coordinates.  A new page object or zoom size invalidates the
    cache automatically.
    """
    Image = deps["Image"]
    ImageTk = deps["ImageTk"]
    binary_preview_image = deps["binary_preview_image"]
    themed_display_image = deps["themed_display_image"]
    if self.image is None:
        raise RuntimeError("没有可显示的页面图像")
    binary = bool(self.binary_preview_var.get())
    key = (id(self.image), int(size[0]), int(size[1]), binary, self.appearance_mode)
    if self.photo is None or self._display_photo_cache_key != key:
        source = self.image
        if (not binary and type(source) is Image.Image and source.mode == "RGB"
                and "transparency" not in source.info and source.size != size
                and themed_display_image is _canonical_themed_display_image
                and normalize_appearance_mode(self.appearance_mode) == "dark"):
            # The same exact worker policy serves manual zoom and navigation.
            # On proven monochrome reductions it applies the dark LUT to L
            # before expanding once; colored and unsupported scans fall back.
            with closing(prepare_page_display(
                source, size, self.appearance_mode, theme=themed_display_image,
                resampling=Image.Resampling.LANCZOS, probe_gray_rgb=True,
            )) as themed:
                self.photo = ImageTk.PhotoImage(themed)
            self._display_photo_cache_key = key
            return self.photo
        native_binary = (binary and binary_preview_image is _canonical_binary_preview_image
                         and type(source) is Image.Image and source.mode == "RGB"
                         and "transparency" not in source.info)
        direct_dark = (native_binary and themed_display_image is _canonical_themed_display_image
                       and normalize_appearance_mode(self.appearance_mode) == "dark")
        if direct_dark:
            # The canonical binary mask has zero saturation, even after resize.
            # Apply the same theme LUT before expanding to RGB once.
            with closing(_resized_binary_preview_mask(source, size)) as mask:
                display = _dark_grayscale_display_image(mask)
        elif native_binary and source.size != size:
            # The three binary RGB channels would be identical. Resize only
            # one channel, then expand at display size before theme processing.
            display = _resized_binary_preview_image(source, size)
        else:
            display = binary_preview_image(source) if binary else source
        resized = themed = display
        try:
            if display.size != size:
                if (not binary and display is source and type(source) is Image.Image
                        and source.mode == "RGB" and "transparency" not in source.info):
                    # Match the large-page worker's bounded proof and resize
                    # path when a user changes zoom after initial loading.
                    resized = resize_rgb_channels(
                        display, size, Image.Resampling.LANCZOS, probe_min_pixels=8_000_000,
                    )
                else:
                    resized = display.resize(size, Image.Resampling.LANCZOS)
            if not direct_dark:
                themed = themed_display_image(resized, self.appearance_mode)
            self.photo = ImageTk.PhotoImage(themed)
        finally:
            # PhotoImage has copied the pixels into Tk. No temporary Pillow
            # buffer belongs to the display cache, including on Tcl failure.
            owned = {id(img): img for img in (display, resized, themed)
                     if img is not source and isinstance(img, Image.Image)}
            for img in owned.values():
                img.close()
        self._display_photo_cache_key = key
    return self.photo

def _current_effective_profile_settings(self, *, deps: dict[str, Any]) -> AppSettings:
    """Resolve the current page's Project Profile template without mutating project settings."""
    effective_page_settings = deps["effective_page_settings"]
    if self.image is None:
        return self.settings
    return effective_page_settings(
        self.settings, self.image.size,
        max(0, int(self.__dict__.get("current_index", 0) or 0)),
    )

def _display_geometry_key(self, *, deps: dict[str, Any]) -> tuple:
    if self.image is None:
        return ()
    s = self.settings
    return (
        id(self.image), int(self.__dict__.get("current_index", 0) or 0),
        int(s.columns),
        str(s.layout_columns_policy), str(s.layout_column_separator_mode),
        str(s.analysis_threshold_mode),
        float(s.manual_x), float(s.gutter), float(s.column_width),
        float(s.start_y), bool(s.crop_to_bottom_y), float(s.bottom_y),
        bool(s.follow_column_deformation), float(s.column_track_block_height),
        float(s.column_track_radius), float(s.body_indent),
        float(s.column_track_max_step), str(s.layout_transform),
        str(getattr(s, "layout_writing_mode", "horizontal-tb") or "horizontal-tb"),
        str(getattr(s, "layout_text_direction", "ltr") or "ltr"),
        str(getattr(s, "profile_header_mode", "auto")),
        str(getattr(s, "profile_footer_mode", "auto")),
        str(getattr(s, "profile_side_content_mode", "none")),
        str(getattr(s, "profile_page_pair_mode", "same")),
        str(getattr(s, "profile_first_page_variant", "A")),
        float(getattr(s, "profile_header_percent", 6.0)),
        float(getattr(s, "profile_footer_percent", 5.0)),
        float(getattr(s, "profile_side_percent", 8.0)),
        float(getattr(s, "profile_side_percent_a", getattr(s, "profile_side_percent", 8.0))),
        float(getattr(s, "profile_side_percent_b", getattr(s, "profile_side_percent", 8.0))),
    )

def _get_cached_display_geometry(self, *, deps: dict[str, Any]):
    """Reuse the same per-page Profile geometry used by detection."""
    page_template_analysis_image = deps["page_template_analysis_image"]
    derive_geometry = deps["derive_geometry"]
    if self.image is None:
        raise RuntimeError("没有可显示的页面图像")
    key = self._display_geometry_key()
    if self._display_geometry_cache is None or self._display_geometry_cache_key != key:
        effective = self._current_effective_profile_settings()
        analysis_image = geometry_analysis_image(
            self.image, effective, max(0, int(self.current_index)),
            prepare=page_template_analysis_image,
            allow_borrow=derive_geometry is _canonical_derive_geometry,
        )
        try:
            self._display_geometry_cache = derive_geometry(analysis_image, effective)
            self._display_geometry_cache_key = key
        finally:
            if analysis_image is not self.image:
                close = getattr(analysis_image, "close", None)
                if callable(close):
                    close()
    return self._display_geometry_cache
