from __future__ import annotations

import colorsys
from contextlib import ExitStack, closing
import ctypes
import os
from pathlib import Path
import re
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

from PIL import Image

from .rgb_resize import _is_exact_gray_rgb
from .widgets.vertical_word import VerticalWordText


LIGHT_PALETTE = {
    "bg": "#f6f7f9",
    "surface": "#ffffff",
    "surface_alt": "#f1f3f6",
    "panel": "#f7f8fa",
    "border": "#d8dde5",
    "text": "#111827",
    "muted": "#68707b",
    "input_bg": "#ffffff",
    "input_fg": "#111827",
    "button": "#f4f5f7",
    "button_hover": "#e7eaee",
    "selection": "#dce8f7",
    "selection_fg": "#111827",
    "canvas": "#30343b",
    "accent": "#4f7cac",
    "accent_hover": "#416a94",
    "success": "#69a875",
    "success_hover": "#588f64",
    "danger": "#9b3a3a",
    "review_present_bg": "#b3fddd",
    "review_absent_bg": "#fce5e8",
    "review_membership_fg": "#111827",
    "review_membership_select_bg": "#c7d5e3",
    "review_membership_select_fg": "#111827",
}

DARK_PALETTE = {
    "bg": "#181c21",
    "surface": "#20252b",
    "surface_alt": "#252b32",
    "panel": "#242a31",
    "border": "#3b434d",
    "text": "#e6edf3",
    "muted": "#9ba7b4",
    "input_bg": "#12171d",
    "input_fg": "#edf2f7",
    "button": "#2b323a",
    "button_hover": "#373f49",
    "selection": "#274963",
    "selection_fg": "#f2f7fb",
    "canvas": "#0f1318",
    "accent": "#76a9d5",
    "accent_hover": "#8bb8df",
    "success": "#67ad73",
    "success_hover": "#78bd84",
    "danger": "#db7b7b",
    "review_present_bg": "#244438",
    "review_absent_bg": "#493038",
    "review_membership_fg": "#edf2f7",
    "review_membership_select_bg": "#36556d",
    "review_membership_select_fg": "#f4f7fa",
}


def normalize_appearance_preference(value: object) -> str:
    """Return a persisted appearance preference: light, dark, or system."""
    normalized = str(value or "").strip().lower()
    return normalized if normalized in {"light", "dark", "system"} else "light"


def normalize_appearance_mode(value: object) -> str:
    """Return a concrete light/dark render mode."""
    return "dark" if str(value or "").strip().lower() == "dark" else "light"


def _run_theme_command(args: tuple[str, ...]) -> str:
    try:
        completed = subprocess.run(
            list(args), capture_output=True, text=True, check=False, timeout=0.8,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return str(completed.stdout or "").strip() if completed.returncode == 0 else ""


def _windows_theme_from_registry_value(value: object) -> str:
    try:
        return "dark" if int(value) == 0 else "light"
    except (TypeError, ValueError):
        return "light"


def _portal_color_scheme(value: object) -> str | None:
    match = re.search(r"uint32\s+([012])", str(value or ""))
    if not match:
        return None
    code = int(match.group(1))
    return "dark" if code == 1 else ("light" if code == 2 else None)


def _gsettings_color_scheme(value: object) -> str | None:
    text = str(value or "").strip().strip("'\"").casefold()
    if "prefer-dark" in text:
        return "dark"
    if "prefer-light" in text:
        return "light"
    return None


def _kde_color_scheme_from_text(value: object) -> str | None:
    section = ""
    for raw_line in str(value or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().casefold()
            continue
        if section != "colors:window" or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        if key.strip().casefold() != "background":
            continue
        try:
            rgb = tuple(max(0, min(255, int(part.strip()))) for part in raw.split(",")[:3])
        except ValueError:
            return None
        if len(rgb) != 3:
            return None
        luminance = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0
        return "dark" if luminance < 0.50 else "light"
    return None


def detect_system_appearance_mode(platform: str | None = None) -> str:
    """Detect the current OS colour preference on Windows, macOS and Linux."""
    current = str(platform or sys.platform).casefold()
    if current.startswith("win"):
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return _windows_theme_from_registry_value(value)
        except (ImportError, OSError, TypeError, ValueError):
            return "light"

    if current == "darwin":
        style = _run_theme_command(("defaults", "read", "-g", "AppleInterfaceStyle"))
        return "dark" if "dark" in style.casefold() else "light"

    gsettings = _gsettings_color_scheme(
        _run_theme_command(("gsettings", "get", "org.gnome.desktop.interface", "color-scheme"))
    )
    if gsettings is not None:
        return gsettings

    portal = _portal_color_scheme(_run_theme_command((
        "gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
        "--object-path", "/org/freedesktop/portal/desktop",
        "--method", "org.freedesktop.portal.Settings.ReadOne",
        "org.freedesktop.appearance", "color-scheme",
    )))
    if portal is not None:
        return portal

    gtk_env = str(os.environ.get("GTK_THEME", "") or "").strip()
    if gtk_env:
        return "dark" if "dark" in gtk_env.casefold() else "light"

    gtk_theme = _run_theme_command(
        ("gsettings", "get", "org.gnome.desktop.interface", "gtk-theme")
    ).strip("'\" ")
    if gtk_theme:
        return "dark" if "dark" in gtk_theme.casefold() else "light"

    try:
        kde_text = (Path.home() / ".config" / "kdeglobals").read_text(
            encoding="utf-8", errors="ignore"
        )
    except OSError:
        kde_text = ""
    return _kde_color_scheme_from_text(kde_text) or "light"


def resolve_appearance_mode(preference: object, *, system_mode: object | None = None) -> str:
    normalized = normalize_appearance_preference(preference)
    if normalized != "system":
        return normalize_appearance_mode(normalized)
    return normalize_appearance_mode(system_mode) if system_mode is not None else detect_system_appearance_mode()


def appearance_palette(mode: object) -> dict[str, str]:
    """Return a copy so callers cannot mutate the shared palette."""
    source = DARK_PALETTE if normalize_appearance_mode(mode) == "dark" else LIGHT_PALETTE
    return dict(source)


# Only probe large RGB displays; small strips retain the existing theme path.
_DARK_GRAY_PROBE_MIN_PIXELS = 4_000_000

# Fixed display-only HSV lookup tables; reuse them across crop renders.
_DARK_REVERSED_VALUE = tuple(
    max(0, min(255, 232 - round(204 * level / 255))) for level in range(256)
)
_DARK_REVERSAL_STRENGTH = tuple(
    max(64, 255 - round(191 * level / 255)) for level in range(256)
)


def _dark_grayscale_display_image(gray: Image.Image) -> Image.Image:
    """Apply the exact zero-saturation theme to a known L-mode display mask."""
    with closing(gray.point(_DARK_REVERSED_VALUE)) as rendered:
        return rendered.convert("RGB")


def themed_display_image(image: Image.Image, mode: object) -> Image.Image:
    """Return a display-only night-friendly rendering of an image.

    Low-saturation paper/text pixels receive a strong luminance reversal, turning
    white paper dark and dark print light. Saturated artwork keeps progressively
    more of its original value so colour identity is not naively RGB-inverted.
    The source object is never mutated. Alpha, when present, is preserved.
    """
    if normalize_appearance_mode(mode) != "dark":
        return image

    # Zero saturation makes the HSV transform exactly the existing gray LUT.
    # Only full pixel proof permits the shortcut; a sparse colored pixel,
    # transparency metadata and alternate image implementations stay native.
    if (type(image) is Image.Image and image.mode == "RGB"
            and "transparency" not in image.info
            and image.width * image.height >= _DARK_GRAY_PROBE_MIN_PIXELS
            and _is_exact_gray_rgb(image)):
        with closing(image.getchannel("R")) as gray:
            return _dark_grayscale_display_image(gray)

    # Only private conversions and bands are owned here. Close full-size
    # intermediates at the phase boundary, including on conversion failure.
    with ExitStack() as bands:
        alpha = (bands.enter_context(closing(image.getchannel("A")))
                 if "A" in image.getbands() else None)
        with ExitStack() as conversions:
            rgb = image if image.mode == "RGB" else conversions.enter_context(
                closing(image.convert("RGB")))
            hsv = conversions.enter_context(closing(rgb.convert("HSV")))
            hue, saturation, value = hsv.split()
            for band in (hue, saturation, value):
                bands.enter_context(closing(band))

        # White paper: 255 -> 28. Black print: 0 -> 232.
        # Highly saturated pixels keep progressively more original brightness.
        with closing(value.point(_DARK_REVERSED_VALUE)) as reversed_value:
            with closing(saturation.point(_DARK_REVERSAL_STRENGTH)) as strength:
                night_value = bands.enter_context(
                    closing(Image.composite(reversed_value, value, strength)))
        with closing(Image.merge("HSV", (hue, saturation, night_value))) as merged:
            rendered = merged.convert("RGB")
        try:
            if alpha is not None:
                rendered.putalpha(alpha)
        except BaseException:
            rendered.close()
            raise
        return rendered


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    channels = []
    for channel in rgb:
        value = channel / 255.0
        channels.append(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _widget_rgb(widget: tk.Misc, value: object) -> tuple[int, int, int] | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        red, green, blue = widget.winfo_rgb(text)
    except tk.TclError:
        return None
    return red // 257, green // 257, blue // 257


_NATIVE_WIDGET_RGB = _widget_rgb
_NATIVE_WINFO_RGB = tk.Misc.winfo_rgb
_NATIVE_WINFO_PARENT = tk.Misc.winfo_parent
_NATIVE_WINFO_VISUAL = tk.Misc.winfo_visual
_NATIVE_WINFO_DEPTH = tk.Misc.winfo_depth
_LITERAL_RGB = re.compile(r"#[0-9a-fA-F]{6}\Z")


def _theme_rgb_memos(widget: tk.Misc, sibling_memos: dict):
    """One paint only: resolve repeated native colors in their Tk context."""
    if (type(widget) not in (tk.Entry, tk.Text, VerticalWordText)
            or _widget_rgb is not _NATIVE_WIDGET_RGB
            or getattr(widget.winfo_rgb, "__func__", None) is not _NATIVE_WINFO_RGB):
        return None, None

    # Tk's native Entry/Text children inherit the parent's screen, visual,
    # depth and colormap; neither widget exposes a visual/colormap override.
    # Tk_GetColor keys its color allocation by name, display/screen and
    # colormap. Share only six-digit numeric RGB names between exact native
    # sibling editors of the same actual Canvas and interpreter. Never
    # share symbolic/system colors or values across different parents.
    # Limit cross-window reuse to fixed high-depth TrueColor maps: indexed
    # visuals can approximate/reallocate colors as other options change.
    parent = widget.master
    shared = None
    if (type(parent) is tk.Canvas and widget.tk is parent.tk
            and getattr(widget.winfo_parent, "__func__", None) is _NATIVE_WINFO_PARENT):
        try:
            if widget.winfo_parent() == str(parent):
                if parent not in sibling_memos:
                    fixed_colors = (
                        getattr(parent.winfo_visual, "__func__", None) is _NATIVE_WINFO_VISUAL
                        and getattr(parent.winfo_depth, "__func__", None) is _NATIVE_WINFO_DEPTH
                        and parent.winfo_visual() == "truecolor"
                        and parent.winfo_depth() >= 24
                    )
                    sibling_memos[parent] = {} if fixed_colors else None
                shared = sibling_memos[parent]
        except tk.TclError:
            pass
    return {}, shared


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(round(value)))) for value in rgb))


def _semantic_dark_color(rgb: tuple[int, int, int], *, foreground: bool) -> str:
    red, green, blue = (component / 255.0 for component in rgb)
    hue, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
    if foreground:
        target_lightness = 0.76 if saturation >= 0.16 else 0.90
        target_saturation = min(0.70, max(0.18, saturation))
    else:
        target_lightness = 0.24 if saturation >= 0.16 else 0.15
        target_saturation = min(0.55, max(0.12, saturation))
    out = colorsys.hls_to_rgb(hue, target_lightness, target_saturation)
    return _hex(tuple(round(channel * 255) for channel in out))


def _dark_option_value(
    widget: tk.Misc,
    option: str,
    original: object,
    *,
    widget_class: str,
    palette: dict[str, str],
    memo: dict | None = None,
    rgb_memo: dict | None = None,
    sibling_rgb_memo: dict | None = None,
) -> str | None:
    if rgb_memo is None:
        rgb = _widget_rgb(widget, original)
    else:
        text = str(original or "").strip()
        resolved = (sibling_rgb_memo if sibling_rgb_memo is not None
                    and _LITERAL_RGB.fullmatch(text) else rgb_memo)
        if text in resolved:
            rgb = resolved[text]
        else:
            rgb = _widget_rgb(widget, original)
            # A Tcl color lookup error is not a stable color observation.
            if rgb is not None:
                resolved[text] = rgb
    if rgb is None:
        return None
    if memo is None:
        return _dark_rgb_option_value(rgb, option, original, widget_class=widget_class, palette=palette)
    # The original spelling matters when an existing color is preserved.
    # The pure transform is keyed by the actual resolved Tk RGB, not the
    # color name alone, including for custom or dynamic symbolic providers.
    key = (rgb, option, str(original), widget_class)
    if key not in memo:
        memo[key] = _dark_rgb_option_value(rgb, option, original, widget_class=widget_class, palette=palette)
    return memo[key]


def _dark_rgb_option_value(
    rgb: tuple[int, int, int], option: str, original: object, *,
    widget_class: str, palette: dict[str, str],
) -> str | None:
    luminance = _relative_luminance(rgb)
    red, green, blue = (component / 255.0 for component in rgb)
    _hue, _lightness, saturation = colorsys.rgb_to_hls(red, green, blue)

    background_options = {
        "background", "activebackground", "selectbackground",
        "highlightbackground", "highlightcolor", "troughcolor",
        "disabledbackground", "readonlybackground", "buttonbackground",
    }
    foreground_options = {
        "foreground", "activeforeground", "disabledforeground",
        "insertbackground", "selectforeground",
    }

    if option in background_options:
        if saturation < 0.16:
            if (
                widget_class in {"Entry", "Text", "Listbox", "Spinbox"}
                and option in {"background", "disabledbackground", "readonlybackground"}
            ):
                return palette["input_bg"]
            if widget_class == "Spinbox" and option == "buttonbackground":
                return palette["button"]
            if widget_class == "Button":
                return palette["button_hover"] if option == "activebackground" else palette["button"]
            if option == "selectbackground":
                return palette["selection"]
            if option in {"highlightbackground", "highlightcolor"}:
                return palette["border"]
            if luminance >= 0.50:
                return palette["surface"]
            # Deliberately preserve already-dark drawing/viewer surfaces.
            return str(original)
        if luminance >= 0.48:
            return _semantic_dark_color(rgb, foreground=False)
        return str(original)

    if option in foreground_options:
        if option == "selectforeground":
            return palette["selection_fg"]
        if saturation < 0.16:
            if luminance <= 0.65:
                return palette["input_fg"] if widget_class in {"Entry", "Text", "Listbox", "Spinbox"} else palette["text"]
            return palette["text"]
        if luminance <= 0.55:
            return _semantic_dark_color(rgb, foreground=True)
        return str(original)

    return None


_CLASSIC_COLOR_OPTIONS = (
    "background",
    "foreground",
    "activebackground",
    "activeforeground",
    "disabledbackground",
    "readonlybackground",
    "buttonbackground",
    "disabledforeground",
    "insertbackground",
    "selectbackground",
    "selectforeground",
    "highlightbackground",
    "highlightcolor",
    "troughcolor",
)


def _configure_appearance_options(widget: tk.Misc, options: dict) -> None:
    """Batch one widget's colors, retaining per-option error isolation."""
    if not options:
        return
    try:
        widget.configure(**options)
    except tk.TclError:
        for option, value in options.items():
            try:
                widget.configure(**{option: value})
            except tk.TclError:
                pass


_NATIVE_COLOR_KEYS = tk.Misc.keys
_NATIVE_COLOR_CGET = tk.Misc.cget
_NATIVE_COLOR_CONFIGURE = tk.Misc.configure


def _capture_light_theme_options(widget: tk.Misc, *, is_ttk: bool) -> dict:
    """Read original colors once from a native classic configuration table."""
    candidate_options = ("foreground",) if is_ttk else _CLASSIC_COLOR_OPTIONS
    if (type(widget) in (tk.Entry, tk.Text, VerticalWordText, tk.Label, tk.Button)
            and getattr(widget.keys, "__func__", None) is _NATIVE_COLOR_KEYS
            and getattr(widget.cget, "__func__", None) is _NATIVE_COLOR_CGET
            and getattr(widget.configure, "__func__", None) is _NATIVE_COLOR_CONFIGURE):
        # Tk's keys() already fetches this entire table. The five-element
        # canonical record contains the current option as its last element;
        # the two-element aliases contain only a canonical option name.
        # Read only the color values, in the legacy order, without another
        # Tcl cget for each. Custom widgets retain their independent reads.
        try:
            split = widget.tk.splitlist
            table = {}
            for raw in split(widget.tk.call(widget._w, "configure")):
                row = split(raw)
                if len(row) == 5:
                    table[row[0][1:]] = row[4]
                elif len(row) != 2:
                    raise ValueError("Unexpected Tk configuration record")
            return {option: table[option] for option in candidate_options if option in table}
        except (tk.TclError, TypeError, ValueError, IndexError):
            pass

    original = {}
    try:
        keys = set(widget.keys())
    except tk.TclError:
        keys = set()
    for option in candidate_options:
        if option not in keys:
            continue
        try:
            value = widget.cget(option)
        except tk.TclError:
            continue
        # Empty ttk colors mean inherit from Style.
        if is_ttk and not str(value or "").strip():
            continue
        original[option] = value
    return original


def apply_classic_widget_appearance(root: tk.Misc, mode: object) -> None:
    """Theme classic Tk descendants while leaving ttk widgets to ttk.Style.

    Original light values are captured per widget and restored exactly when the
    user returns to light mode. This lets semantic warning colours and custom
    button colours survive repeated light/dark toggles.
    """
    normalized = normalize_appearance_mode(mode)
    palette = appearance_palette(normalized)
    # Scope the memo to this palette and traversal; never retain widget state.
    memo = {}
    sibling_rgb_memos = {}
    stack: list[tk.Misc] = [root]
    while stack:
        widget = stack.pop()
        try:
            stack.extend(widget.winfo_children())
        except tk.TclError:
            continue
        is_ttk = isinstance(widget, ttk.Widget)
        if bool(getattr(widget, "_pc_skip_classic_appearance", False)):
            continue
        original = getattr(widget, "_pc_light_theme_options", None)
        if normalized == "light":
            if isinstance(original, dict):
                _configure_appearance_options(widget, original)
                try:
                    delattr(widget, "_pc_light_theme_options")
                except AttributeError:
                    pass
            continue

        if not isinstance(original, dict):
            original = _capture_light_theme_options(widget, is_ttk=is_ttk)
            try:
                setattr(widget, "_pc_light_theme_options", original)
            except Exception:
                pass

        widget_class = str(widget.winfo_class() or "")
        updates = {}
        rgb_memo, sibling_rgb_memo = _theme_rgb_memos(widget, sibling_rgb_memos)
        for option, value in original.items():
            themed = _dark_option_value(
                widget, option, value, widget_class=widget_class, palette=palette, memo=memo,
                rgb_memo=rgb_memo, sibling_rgb_memo=sibling_rgb_memo,
            )
            if themed is None:
                continue
            updates[option] = themed
        _configure_appearance_options(widget, updates)


def apply_native_titlebar_appearance(window: tk.Misc, mode: object) -> None:
    """Ask Windows DWM to match an app Toplevel title bar to light/dark mode.

    Tk's client window is wrapped by a native top-level HWND on Windows, so the
    DWM attribute must be applied to the parent HWND. Unsupported Windows builds
    and non-Windows platforms intentionally fall back to the operating-system
    title-bar appearance.
    """
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        client_hwnd_value = int(window.winfo_id())
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi

        # Declare pointer-sized signatures explicitly. Without these ctypes
        # defaults HWND arguments/return values to 32-bit c_int, which can
        # truncate handles in the 64-bit Windows build used by most users.
        get_parent = user32.GetParent
        get_parent.argtypes = [ctypes.c_void_p]
        get_parent.restype = ctypes.c_void_p
        parent_hwnd_value = get_parent(ctypes.c_void_p(client_hwnd_value))
        native_hwnd = ctypes.c_void_p(parent_hwnd_value or client_hwnd_value)

        set_attribute = dwmapi.DwmSetWindowAttribute
        set_attribute.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint,
        ]
        set_attribute.restype = ctypes.c_long

        enabled = ctypes.c_int(1 if normalize_appearance_mode(mode) == "dark" else 0)
        # Attribute 20 is used by current Windows 10/11. Attribute 19 is the
        # compatibility value used by earlier Windows 10 builds.
        result = int(
            set_attribute(
                native_hwnd, 20, ctypes.byref(enabled), ctypes.sizeof(enabled)
            )
        )
        if result != 0:
            set_attribute(
                native_hwnd, 19, ctypes.byref(enabled), ctypes.sizeof(enabled)
            )
    except (
        AttributeError, OSError, TypeError, ValueError, ctypes.ArgumentError, tk.TclError
    ):
        return


def usage_guide_palette(mode: object) -> dict[str, str]:
    """Palette for the guide's intentionally custom classic-Tk card layout."""
    if normalize_appearance_mode(mode) == "dark":
        return {
            "bg": "#181c21",
            "surface": "#20252b",
            "sidebar": "#242a31",
            "border": "#3b434d",
            "text": "#e6edf3",
            "muted": "#9ba7b4",
            "accent": "#76a9d5",
            "accent_soft": "#263d52",
            "tip": "#222a33",
        }
    return {
        "bg": "#f5f7fb",
        "surface": "#ffffff",
        "sidebar": "#eef2f6",
        "border": "#dde3ea",
        "text": "#111827",
        "muted": "#667085",
        "accent": "#4f7cac",
        "accent_soft": "#e9f1f9",
        "tip": "#f7f9fc",
    }
