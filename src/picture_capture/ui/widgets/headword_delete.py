"""Preserve supplementary headword scalars during native Tk 8.6 edits."""

from bisect import bisect_left, bisect_right
import tkinter as tk

from .event_aliases import bind_event_aliases


def _utf16_offsets(text: str) -> list[int]:
    offsets = [0]
    for char in text:
        offsets.append(offsets[-1] + (2 if ord(char) > 0xFFFF else 1))
    return offsets


def _scalar_delete_span(offsets, caret, selection, *, backward):
    if selection is not None and (selection[0] < selection[1]
            or (selection[0] == selection[1] and selection[0] not in offsets)):
        # Two distinct native Text marks may both map to the same
        # UTF-16 half offset (different truncated UTF-8 prefixes).
        # Expand that actual selection instead of deleting at the caret.
        # Equal *whole* offsets keep the historical empty-span behavior.
        start, end = selection
    elif backward and caret > 0:
        start = end = caret
        start -= 1
    elif not backward and caret < offsets[-1]:
        start, end = caret, caret + 1
    else:
        return None
    return bisect_right(offsets, start) - 1, bisect_left(offsets, end)


def _text_position_reader(widget, original, offsets=None):
    """Resolve native Text marks from an intact logical value."""
    # Windows Tk returns a UTF-16 surrogate when a Text mark lies
    # inside a supplementary character; some Unix builds instead
    # return truncated UTF-8 bytes as surrogate escapes. Both are
    # views of the same intact string, not replacement characters.
    utf16 = original.encode("utf-16-le", errors="surrogatepass")
    encoded = byte_offsets = None

    def text_position(index):
        nonlocal encoded, byte_offsets, offsets
        prefix = widget.get("1.0", index)
        units = prefix.encode("utf-16-le", errors="surrogatepass")
        if utf16.startswith(units):
            return len(units) // 2
        try:
            # Ordinary prefixes use the UTF-16 witness above. Construct
            # byte offsets only for the exceptional truncated-byte form.
            if encoded is None:
                encoded = original.encode("utf-8", errors="surrogateescape")
                byte_offsets = [0]
                for char in original:
                    byte_offsets.append(byte_offsets[-1] + len(char.encode("utf-8", errors="surrogateescape")))
                if offsets is None:
                    offsets = _utf16_offsets(original)
            part = prefix.encode("utf-8", errors="surrogateescape")
        except UnicodeEncodeError:
            return None
        if not encoded.startswith(part):
            return None
        scalar = bisect_right(byte_offsets, len(part)) - 1
        if byte_offsets[scalar] == len(part):
            return offsets[scalar]
        if offsets[scalar + 1] - offsets[scalar] == 2:
            return offsets[scalar] + 1
        return None
    return text_position


def _utf16_edit_state(widget, *, require_editable: bool = True):
    """Read logical text and positions only for UTF-16-indexed headword widgets."""
    vertical = isinstance(widget, tk.Text)
    if require_editable and str(widget.cget("state")) != "normal":
        return None
    original = widget.get("1.0", "end-1c") if vertical else widget.get()
    if not any(ord(char) > 0xFFFF for char in original):
        return None
    offsets = _utf16_offsets(original)
    end = offsets[-1]
    # Tk 8.6 Text can change its reported line length when a mark itself
    # splits a non-BMP character. Inspect Tcl's representation of the
    # unsplit value instead of trusting that mutable Text index.
    if int(widget.tk.call("string", "length", original)) != end:
        return None
    if vertical:
        if "\n" in original:
            return None   # this adapter is only for single-headword Text
        text_position = _text_position_reader(widget, original, offsets)
        caret = text_position("insert")
        selected = widget.tag_ranges("sel")
        selection = tuple(text_position(i) for i in selected) if len(selected) == 2 else None
    else:
        caret = widget.index("insert")
        selection = (widget.index("sel.first"), widget.index("sel.last")) if widget.selection_present() else None
    return original, offsets, caret, selection


def _valid_edit_positions(offsets, caret, selection):
    return (caret is not None and 0 <= caret <= offsets[-1]
            and (selection is None or (None not in selection
                 and 0 <= selection[0] <= selection[1] <= offsets[-1])))


def _delete_utf16_split(widget, *, backward: bool) -> bool:
    """Return False for native scalar-indexed widgets (e.g. Tk 9)."""
    state = _utf16_edit_state(widget)
    if state is None:
        return False
    original, offsets, caret, selection = state
    if not _valid_edit_positions(offsets, caret, selection):
        return True
    span = _scalar_delete_span(offsets, caret, selection, backward=backward)
    if span is None:
        return True
    start, stop = span
    _write_logical_edit(widget, original[:start] + original[stop:], offsets[start])
    return True


def _write_logical_edit(widget, edited: str, caret: int) -> None:
    """Replace a complete logical value, never a native partial byte range."""
    if isinstance(widget, tk.Text):
        widget.replace("1.0", "end-1c", edited)
        widget.tag_remove("sel", "1.0", "end")
        widget.mark_set("insert", f"1.{caret}")
        widget.see("insert")
    else:
        # Tk 8.6 Entry can mis-delete even a range whose ends are valid
        # UTF-16 indices. Main and Review normally bind a StringVar, but
        # an Entry can also exist without preview/variable wiring.
        variable = widget.cget("textvariable")
        if variable:
            widget.setvar(variable, edited)
        else:
            widget.delete(0, tk.END)
            widget.insert(0, edited)
        widget.selection_clear()
        widget.icursor(caret)



def _windows_entry_backspace_fallback(widget) -> bool:
    """Replace the unsafe native Win32 Entry backwards-scalar deletion."""
    if not isinstance(widget, tk.Entry) or widget.tk.call("tk", "windowingsystem") != "win32":
        return False
    state = _utf16_edit_state(widget)
    if state is None:
        return False
    _original, offsets, caret, selection = state
    if selection is not None or not _valid_edit_positions(offsets, caret, selection):
        return False
    span = _scalar_delete_span(offsets, caret, None, backward=True)
    # On Win32 Tk 8.6 the modified BackSpace class fallback can split a
    # supplementary scalar even at a whole-scalar caret. Limit our repair
    # to that target; selections, BMP edits and other platforms retain
    # their native modifier-specific behavior.
    if span is None or offsets[span[1]] - offsets[span[0]] != 2:
        return False
    return _delete_utf16_split(widget, backward=True)



def _legacy_control_edit(widget, event) -> bool:
    """Protect native Tk's enabled Emacs-style destructive class bindings.

    These operations use Tcl character/code-unit ranges, including ordinary
    whole-scalar carets. Determine the enabled native binding first, then
    perform its equivalent single-headword scalar operation. Do not invent a
    shortcut on platforms/custom classes where the native action differs.
    """
    key = event.keysym
    if key not in {"h", "d", "k", "t"} or not event.state & 0x4 or event.state & (0x1 | 0x8 | 0x20000):
        return False
    state = _utf16_edit_state(widget)
    if state is None:
        return False
    vertical = isinstance(widget, tk.Text)
    klass = widget.winfo_class()
    if klass != ("Text" if vertical else "Entry"):
        return False
    # Match only the standard class commands. In particular Text Control-h
    # ignores a selection whereas EntryBackspace deletes it.
    expected = ({"h": "%W delete insert-1c", "d": "%W delete insert",
                 "k": "%W delete insert {insert lineend}", "t": "tk::TextTranspose %W"}
                if vertical else
                {"h": "tk::EntryBackspace %W", "d": "%W delete insert",
                 "k": "%W delete insert end", "t": "tk::EntryTranspose %W"})
    try:
        binding = widget.bind_class(klass, f"<Control-{key}>")
        if expected[key] not in binding or widget.tk.getboolean(widget.getvar("tk_strictMotif")):
            return False
    except (tk.TclError, TypeError, ValueError):
        return False
    original, offsets, caret, selection = state
    if not _valid_edit_positions(offsets, caret, selection):
        return True
    # Match the action at the corresponding whole-scalar caret (the
    # right edge), exactly like native printable insertion preparation.
    position = bisect_left(offsets, caret)
    if key == "t":
        stop = position + int(position < len(original))
        if stop >= 2:
            edited = (original[:stop - 2] + original[stop - 1] + original[stop - 2]
                      + original[stop:])
            _write_logical_edit(widget, edited, offsets[stop])
        return True
    if key == "k":
        span = (position, len(original))
    else:
        span = _scalar_delete_span(
            offsets, offsets[position],
            selection if key == "h" and not vertical else None,
            backward=key == "h",
        )
    if span is not None and span[0] < span[1]:
        start, stop = span
        _write_logical_edit(widget, original[:start] + original[stop:], offsets[start])
    return True


def _prepare_native_edit(widget) -> bool:
    """Repair split marks before native insertion/cut/paste; True blocks ambiguity."""
    state = _utf16_edit_state(widget)
    if state is None:
        return False
    original, offsets, caret, selection = state
    if not _valid_edit_positions(offsets, caret, selection):
        return True
    fixed_caret = offsets[bisect_left(offsets, caret)]
    fixed_selection = None if selection is None else (
        offsets[bisect_right(offsets, selection[0]) - 1],
        offsets[bisect_left(offsets, selection[1])],
    )
    if fixed_caret == caret and fixed_selection == selection:
        return False
    if isinstance(widget, tk.Text):
        # Merely moving a split Text mark does not restore its original
        # character segmentation on Tk 8.6. Rebuild the identical logical
        # value first, then set whole-scalar marks on that clean value.
        widget.replace("1.0", "end-1c", original)
        widget.tag_remove("sel", "1.0", "end")
        widget.mark_set("insert", f"1.{fixed_caret}")
        if fixed_selection:
            widget.tag_add("sel", f"1.{fixed_selection[0]}", f"1.{fixed_selection[1]}")
    else:
        widget.icursor(fixed_caret)
        if fixed_selection:
            widget.selection_range(*fixed_selection)
        else:
            widget.selection_clear()
    # Class bindings retain the platform's own cut, paste and input behavior.
    return False


def _copy_utf16_selection(widget) -> bool:
    """Copy the complete logical scalar selection without changing its marks."""
    # Copy is not a page edit. A read-only editor must still be allowed to
    # copy its selected text, with the same scalar protection as a live one.
    state = _utf16_edit_state(widget, require_editable=False)
    if state is None:
        return False
    original, offsets, _caret, selection = state
    if selection is None:
        return False
    if (None in selection or not 0 <= selection[0] <= selection[1] <= offsets[-1]):
        return True  # do not replace the clipboard with ambiguous bytes
    start = bisect_right(offsets, selection[0]) - 1
    stop = bisect_left(offsets, selection[1])
    # A native nonempty Text selection can map to an equal half offset.
    # Floor/ceiling still span the complete selected scalar.
    if start >= stop:
        return True
    selected = original[start:stop]
    widget.clipboard_clear()
    widget.clipboard_append(selected)
    return True


def _primary_selection_edit(widget, event) -> bool:
    """Use X11's PRIMARY insertion position, not the ordinary clipboard."""
    klass = widget.winfo_class()
    if klass not in {"Entry", "Text"} or widget.tk.call("tk", "windowingsystem") != "x11":
        return False
    if str(widget.cget("state")) != "normal":
        return False
    vertical = klass == "Text"
    # Preserve platform-specific or custom bindings outside the standard
    # native X11 PRIMARY class action.
    binding = widget.bind_class(klass, "<<PasteSelection>>")
    command = "tk::TextPasteSelection" if vertical else "tk::EntryPaste"
    if command not in binding:
        return False
    try:
        strict = widget.tk.getboolean(widget.getvar("tk_strictMotif"))
    except (tk.TclError, ValueError):
        return False
    try:
        moved = widget.tk.getboolean(widget.getvar("tk::Priv(mouseMoved)"))
    except tk.TclError:
        moved = False  # native script specifically allows an absent flag
    except ValueError:
        return False
    if moved and not strict:
        return False  # native middle-button drag must not paste
    try:
        owner = widget.selection_own_get(selection="PRIMARY")
    except (tk.TclError, KeyError):
        owner = None
    state = (_utf16_edit_state(owner, require_editable=False)
             if owner is not None and hasattr(owner, "_pc_native_edit_guard") else None)
    try:
        if state is not None:
            original, offsets, _caret, selection = state
            if selection is None or None in selection or not 0 <= selection[0] <= selection[1] <= offsets[-1]:
                return True
            start = bisect_right(offsets, selection[0]) - 1
            stop = bisect_left(offsets, selection[1])
            if start >= stop:
                return True
            text = original[start:stop]
        else:
            text = widget.tk.call("::tk::GetSelection", str(widget), "PRIMARY")
            if not isinstance(text, str):
                widget.bell()
                return True
        text.encode("utf-8", errors="strict")
    except tk.TclError:
        return False  # no available PRIMARY; preserve native no-data behavior
    except UnicodeEncodeError:
        widget.bell()
        return True  # external malformed selection cannot be safely reconstructed
    if not text:
        return False
    try:
        if vertical:
            gap = widget.tk.call("tk::TextClosestGap", str(widget), event.x, event.y)
            widget.mark_set("insert", gap)
        else:
            gap = widget.tk.call("tk::EntryClosestGap", str(widget), event.x)
            widget.icursor(gap)
        if _prepare_native_edit(widget):
            return True
        widget.insert("insert", text)
        widget.focus_set()
    except (tk.TclError, ValueError):
        return True  # never retry a possibly completed insertion
    return True


def bind_headword_keyboard(widget, may_edit, *, clipboard_guard=None) -> None:
    """Keep edit ownership guards and native shortcuts; protect split scalars."""
    def on_key(event):
        decision = may_edit(event)
        if decision is not None:
            return decision
        if event.keysym in ("Delete", "BackSpace"):
            if not event.state & (0x1 | 0x4 | 0x8 | 0x20000):
                if _delete_utf16_split(widget, backward=event.keysym == "BackSpace"):
                    return "break"
            # Modifier-specific class bindings can delete a whole word or
            # fall back to ordinary deletion on another platform. Preserve
            # that native policy, but first repair any split scalar marks.
            elif ((event.keysym == "BackSpace" and _windows_entry_backspace_fallback(widget))
                  or _prepare_native_edit(widget)):
                return "break"
        elif _legacy_control_edit(widget, event):
            return "break"
        elif getattr(event, "char", "").isprintable():
            if _prepare_native_edit(widget):
                return "break"
        return None

    def on_clipboard(event):
        decision = clipboard_guard(event) if clipboard_guard is not None else None
        if decision is not None:
            return decision
        return "break" if _prepare_native_edit(widget) else None

    def on_primary(event):
        decision = clipboard_guard(event) if clipboard_guard is not None else None
        if decision is not None:
            return decision
        return "break" if _primary_selection_edit(widget, event) else None

    def on_clear(event):
        # The native Clear command deletes a selection without touching the
        # clipboard. Apply the same page/row ownership guard as Cut first.
        decision = clipboard_guard(event) if clipboard_guard is not None else None
        if decision is not None:
            return decision
        state = _utf16_edit_state(widget)
        if state is None:
            return None
        original, offsets, caret, selection = state
        if selection is None:
            return None  # Clear does not delete a character at an empty caret.
        if not _valid_edit_positions(offsets, caret, selection):
            return "break"
        start = bisect_right(offsets, selection[0]) - 1
        stop = bisect_left(offsets, selection[1])
        if start < stop:
            _write_logical_edit(widget, original[:start] + original[stop:], offsets[start])
        return "break"

    # A delayed Windows native-character recovery must acquire the same
    # edit ownership as cut/paste, including simplified-row identity.
    widget._pc_native_edit_guard = clipboard_guard
    widget.bind("<KeyPress>", on_key)
    bind_event_aliases(widget, ("<<Cut>>", "<<Paste>>"), on_clipboard)
    widget.bind("<<Clear>>", on_clear)
    widget.bind("<<PasteSelection>>", on_primary)
    widget.bind("<<Copy>>", lambda _event: "break" if _copy_utf16_selection(widget) else None)
