"""Main workspace quick-settings validation and persistence behavior.

All source pixels, Profile percent/pixel conversions, current app callback
seams and settings fields remain controlled by the owning GUI instance.
"""
from __future__ import annotations
from copy import copy
from .settings.ratio_text import percent_text_to_ratio
from ..profile.ocr_parameter_contract import (
    validate_separator_safety_px, profile_validation_changed,
    validate_reviewed_input,
)
from .settings.parameter_validation import validate_shared_edited_settings
from typing import Any
import tkinter as tk
from ..proofreading.main_editor_sync import stage_main_only_editor_draft_for_view


def apply_quick_settings(self, show_status: bool = True, persist: bool = False, silent_errors: bool = False, *, deps: dict[str, Any]) -> bool:
    LAYOUT_PERCENT_AXES = deps["LAYOUT_PERCENT_AXES"]
    _layout_percent_to_pixels = deps["_layout_percent_to_pixels"]
    normalize_content_font_setting = deps["normalize_content_font_setting"]
    language_effective_settings = deps["language_effective_settings"]
    LENS_MODE_VALUES = deps["LENS_MODE_VALUES"]
    re = deps["re"]
    if getattr(self, "_batch_active", False):
        self.status_var.set("批量任务运行中，参数修改将在任务结束后再进行。")
        return False
    if not stage_main_only_editor_draft_for_view(self):
        return False
    try:
        # Validate on a private copy; do not mutate live project settings until
        # every conversion and cross-field check has succeeded. Preserve the
        # original object identity shared by the project and its controllers.
        candidate = copy(self.settings)
        pending = {}

        def stage(name, value):
            setattr(candidate, name, value)
            pending[name] = getattr(candidate, name)

        previous_ocr_language = str(getattr(candidate, "ocr_language", "") or "")
        original_geometry = {
            name: self._quick_geometry_value(name)
            for name in LAYOUT_PERCENT_AXES
            if name in self.quick_vars
        }
        for name, var in self.quick_vars.items():
            # Traced geometry controls record which representation was edited.
            # Do not re-apply a rounded display percentage on unrelated edits.
            if (
                name in original_geometry
                and getattr(self, "_quick_trace_ready", False)
                and name in getattr(self, "quick_pixel_vars", {})
                and name not in self._quick_geometry_edit_source
            ):
                continue
            geometry_source = self._quick_geometry_edit_source.get(name, "percent")
            if (
                name in original_geometry
                and geometry_source == "pixel"
                and name in getattr(self, "quick_pixel_vars", {})
            ):
                value = int(round(float(self.quick_pixel_vars[name].get().strip())))
            else:
                value = self.quick_field_casts[name](var.get())
            # Validate the raw user value before AppSettings' compatibility
            # setters normalize/clamp display values.
            # The shared contract is intentionally a no-op for unreviewed
            # fields and also resolves compact-menu-only bounds.
            value = validate_reviewed_input(name, value)
            if name in original_geometry:
                if (
                    geometry_source != "pixel"
                    and self.image is not None
                    and name in LAYOUT_PERCENT_AXES
                ):
                    percent = float(value)
                    if not 0.0 <= percent <= 100.0:
                        raise ValueError(f"{name} 必须在 0–100% 之间。")
                    value = _layout_percent_to_pixels(self.image, name, percent)
                else:
                    value = int(value)
                if value < 0:
                    raise ValueError(f"{name} 不能小于 0。")
                changed = value != original_geometry[name]
                horizontal = not str(
                    getattr(candidate, "layout_writing_mode", "horizontal-tb") or "horizontal-tb"
                ).startswith("vertical")
                if self.image is not None and horizontal and name == "start_y" and str(
                    getattr(candidate, "profile_header_mode", "auto") or "auto"
                ) == "present":
                    if value > self.image.height:
                        raise ValueError(f"页眉Y必须在原图 0–{self.image.height} 之间。")
                    if changed:
                        percent = value * 100.0 / max(1, self.image.height)
                        if percent > 35.0:
                            raise ValueError("页眉不能超过原图高度的 35%。")
                        stage("profile_header_percent", round(percent, 6))
                elif self.image is not None and horizontal and name == "bottom_y" and str(
                    getattr(candidate, "profile_footer_mode", "auto") or "auto"
                ) == "present":
                    if value > self.image.height:
                        raise ValueError(f"页尾Y必须在原图 0–{self.image.height} 之间。")
                    if changed:
                        percent = (
                            (self.image.height - value)
                            * 100.0
                            / max(1, self.image.height)
                        )
                        if not 0.0 <= percent <= 35.0:
                            raise ValueError("页尾必须位于原图底部 35% 范围内。")
                        stage("profile_footer_percent", round(percent, 6))
                if not changed:
                    # The effective template coordinate may differ from the
                    # underlying project baseline; an unchanged edit is a no-op.
                    continue
                value = int(value)
            if name == "paddle_separator_safety_px":
                # Legacy out-of-range values must not block an unrelated
                # quick edit or silently migrate existing projects.
                if value == getattr(self.settings, name):
                    continue
                value = validate_separator_safety_px(value)
            if name == "main_entry_x_ratio":
                if not 0 <= float(value) <= 125:
                    raise ValueError("词条文本框偏移必须在 0–125% 之间。")
                value = percent_text_to_ratio(var.get())
            stage(name, value)
        for font_setting_name in (
            "main_entry_font_family",
            "illustration_label_font_family",
            "crop_preview_font_family",
            "review_entry_font_family",
            "review_simplified_font_family",
        ):
            stage(
                font_setting_name,
                normalize_content_font_setting(getattr(candidate, font_setting_name, "")),
            )
        current_ocr_language = str(getattr(candidate, "ocr_language", "") or "")
        if current_ocr_language != previous_ocr_language:
            for setting_name, setting_value in language_effective_settings(
                current_ocr_language, candidate.layout_writing_mode,
            ).items():
                if hasattr(candidate, setting_name):
                    stage(setting_name, setting_value)
        # Lens always follows the active headword OCR language, including
        # old projects that still carry a historical independent value.
        stage("paddle_lens_language", current_ocr_language)
        # Diagnostic view flags live only in the UI; never attempt to
        # persist an ad-hoc BooleanVar onto the slotted AppSettings model.
        for name, var in self.quick_bool_vars.items():
            if hasattr(candidate, name):
                stage(name, bool(var.get()))
        for name, var in getattr(self, "quick_color_vars", {}).items():
            value = str(var.get()).strip()
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                raise ValueError(f"{name} 不是有效的 #RRGGBB 颜色")
            stage(name, value.lower())
        if not (candidate.paddle_use_paddleocr or candidate.paddle_compare_tesseract
                or candidate.paddle_tesseract_rescue or candidate.paddle_enable_lens):
            raise ValueError("OCR引擎至少需要勾选一个。")
        stage("paddle_lens_mode", LENS_MODE_VALUES.get(self.lens_mode_var.get(), candidate.paddle_lens_mode))
        stage("hide_overlays", bool(self.hide_var.get()))
        stage("polygon_mode", bool(self.polygon_var.get()))
        changed_fields = {name for name in pending
                          if getattr(self.settings, name) != getattr(candidate, name)}
        validate_shared_edited_settings(candidate, changed_fields)
        if profile_validation_changed(self.settings, candidate):
            stage("profile_last_validated_pages", [])
        for name, value in pending.items():
            setattr(self.settings, name, value)
        if persist:
            self.save_settings()
            # Explicit save or a transition may win the debounce race.
            cancel_quick_autosave(self)
            self._quick_draft_pending = False
        self.sync_quick_settings()
        self.redraw()
        if self.autosave_var.get(): self.toggle_autosave()
        if show_status: self.status_var.set("主界面参数已应用" + ("并保存" if persist else ""))
        return True
    except Exception as exc:
        if not silent_errors:
            self.show_error("参数无效", exc)
        return False


# Physical quick-edit percent/pixel and autosave handlers.

def _quick_percent_parameter_changed(self, name: str, *, deps: dict[str, Any]) -> None:
    _layout_percent_to_pixels = deps["_layout_percent_to_pixels"]
    if not getattr(self, "_quick_trace_ready", False):
        return
    if getattr(self, "_quick_syncing", False):
        return
    self._quick_geometry_edit_source[name] = "percent"
    try:
        percent = float(self.quick_vars[name].get().strip().rstrip("%"))
        if self.image is not None and 0.0 <= percent <= 100.0:
            pixels = _layout_percent_to_pixels(self.image, name, percent)
            self._quick_syncing = True
            try:
                self.quick_pixel_vars[name].set(str(int(pixels)))
            finally:
                self._quick_syncing = False
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    self._quick_parameter_changed()

def _quick_pixel_parameter_changed(self, name: str, *, deps: dict[str, Any]) -> None:
    _layout_pixels_to_percent = deps["_layout_pixels_to_percent"]
    _format_layout_percent = deps["_format_layout_percent"]
    if not getattr(self, "_quick_trace_ready", False):
        return
    if getattr(self, "_quick_syncing", False):
        return
    self._quick_geometry_edit_source[name] = "pixel"
    try:
        pixels = int(round(float(self.quick_pixel_vars[name].get().strip())))
        if pixels >= 0 and self.image is not None:
            percent = _layout_pixels_to_percent(self.image, name, pixels)
            self._quick_syncing = True
            try:
                self.quick_vars[name].set(_format_layout_percent(percent))
            finally:
                self._quick_syncing = False
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    self._quick_parameter_changed()

def _quick_parameter_changed(self, *_args, immediate: bool = False, deps: dict[str, Any]) -> None:
    tk = deps["tk"]
    if not getattr(self, "_quick_trace_ready", False):
        return
    if getattr(self, "_quick_syncing", False):
        return
    self._quick_draft_pending = True
    cancel_quick_autosave(self, tk=tk)
    delay = 1 if immediate else 450
    self._quick_autosave_job = self.after(delay, self._run_quick_autosave)

def cancel_quick_autosave(self, *, tk=tk) -> None:
    job = getattr(self, "_quick_autosave_job", None)
    if job is not None:
        try:
            self.after_cancel(job)
        except tk.TclError:
            pass
        self._quick_autosave_job = None


def flush_pending_quick_settings(self) -> bool:
    """Apply a draft against its outgoing image before replacing the view.

    A failed debounce is still a draft even though its timer has fired.
    Ordinary PDIC/PPP saves remain independent of parameter validation.
    """
    if not (getattr(self, "_quick_draft_pending", False)
            or getattr(self, "_quick_autosave_job", None) is not None):
        return True
    if self.apply_quick_settings(show_status=False, persist=True, silent_errors=True):
        return True
    self.status_var.set("快捷参数尚未保存，已保留输入；请修正参数或检查保存错误后重试。")
    return False


def _quick_geometry_value(self, name: str, *, deps: dict[str, Any]) -> int:
    """Return one main-panel layout value in the public coordinate contract."""
    raw = int(getattr(self.settings, name, 0) or 0)
    if self.image is None:
        return raw
    horizontal = not str(
        getattr(self.settings, "layout_writing_mode", "horizontal-tb") or "horizontal-tb"
    ).startswith("vertical")
    if horizontal and name == "start_y" and str(
        getattr(self.settings, "profile_header_mode", "auto") or "auto"
    ) == "present":
        return round(
            self.image.height
            * float(getattr(self.settings, "profile_header_percent", 0.0) or 0.0)
            / 100.0
        )
    if horizontal and name == "bottom_y" and str(
        getattr(self.settings, "profile_footer_mode", "auto") or "auto"
    ) == "present":
        return round(
            self.image.height
            * (
                1.0
                - float(getattr(self.settings, "profile_footer_percent", 0.0) or 0.0)
                / 100.0
            )
        )
    return raw


# Physical quick-color and autosave UI behavior.

def _style_color_button(button: tk.Button, color: str, *, deps: dict[str, Any]) -> None:
    tk = deps["tk"]
    color = str(color or "#ff0000")
    try:
        button.configure(bg=color, activebackground=color, text="")
    except tk.TclError:
        button.configure(text=color)

def choose_overlay_color(self, setting_name: str, button: tk.Button, *, deps: dict[str, Any]) -> None:
    colorchooser = deps["colorchooser"]
    current = str(getattr(self.settings, setting_name, "#ff0000"))
    _rgb, chosen = colorchooser.askcolor(color=current, parent=self, title="选择颜色")
    if not chosen:
        return
    chosen = str(chosen).lower()
    if hasattr(self, "quick_color_vars") and setting_name in self.quick_color_vars:
        self.quick_color_vars[setting_name].set(chosen)
    setattr(self.settings, setting_name, chosen)
    self._style_color_button(button, chosen)
    self._quick_parameter_changed(immediate=True)

def _apply_overlay_visibility_toggle(self, setting_name: str, variable: tk.BooleanVar) -> None:
    """Apply a visual setting without discarding an active headword draft."""
    if not stage_main_only_editor_draft_for_view(self):
        variable.set(bool(getattr(self.settings, setting_name)))
        return
    setattr(self.settings, setting_name, bool(variable.get()))
    if setting_name == "show_rulers" and not bool(variable.get()):
        self._hide_ruler_hint()
    self._quick_parameter_changed(immediate=True)
    self.redraw()

def _run_quick_autosave(self) -> None:
    self._quick_autosave_job = None
    # While the user is halfway through typing a numeric value, validation
    # can fail temporarily. Silent live-save simply waits for the next edit;
    # the explicit 保存参数 button still reports an error immediately.
    self.apply_quick_settings(show_status=False, persist=True, silent_errors=True)

def _refresh_quick_coordinate_labels(self) -> None:
    if not hasattr(self, "quick_field_labels"):
        return
    labels = {
        "start_y": "正文起始Y：",
        "manual_x": "首栏X：",
    }
    for name, label in labels.items():
        widget = self.quick_field_labels.get(name)
        if widget is not None:
            widget.configure(text=label)
