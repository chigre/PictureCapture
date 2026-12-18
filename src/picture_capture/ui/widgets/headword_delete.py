"""Preserve supplementary headword scalars during native Tk 8.6 edits."""

from bisect import bisect_left, bisect_right
import tkinter as tk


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
    vertical = isinstance(widget, tk.Text)
    span = _scalar_delete_span(offsets, caret, selection, backward=backward)
    if span is None:
        return True
    start, stop = span
    edited = original[:start] + original[stop:]
    if vertical:
        widget.replace("1.0", "end-1c", edited)
        widget.tag_remove("sel", "1.0", "end")
        widget.mark_set("insert", f"1.{offsets[start]}")
        widget.see("insert")
    else:
        # Tk 8.6 Entry can mis-delete even a range whose ends are valid
        # UTF-16 indices. Main and Review normally bind a StringVar, but
        # an Entry can also exist without preview/variable wiring. Replace
        # the complete logical value instead of delegating a partial
        # code-unit deletion to Tk.
        variable = widget.cget("textvariable")
        if variable:
            widget.setvar(variable, edited)
        else:
            widget.delete(0, tk.END)
            widget.insert(0, edited)
        widget.selection_clear()
        widget.icursor(offsets[start])
    return True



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
        elif getattr(event, "char", "").isprintable():
            if _prepare_native_edit(widget):
                return "break"
        return None

    def on_clipboard(event):
        decision = clipboard_guard(event) if clipboard_guard is not None else None
        if decision is not None:
            return decision
        return "break" if _prepare_native_edit(widget) else None

    # A delayed Windows native-character recovery must acquire the same
    # edit ownership as cut/paste, including simplified-row identity.
    widget._pc_native_edit_guard = clipboard_guard
    widget.bind("<KeyPress>", on_key)
    widget.bind("<<Cut>>", on_clipboard)
    widget.bind("<<Paste>>", on_clipboard)
    widget.bind("<<Copy>>", lambda _event: "break" if _copy_utf16_selection(widget) else None)
