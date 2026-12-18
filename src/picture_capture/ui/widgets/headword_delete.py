"""Make Tk 8.6 Delete/Backspace atomic for supplementary headword characters."""

from bisect import bisect_left, bisect_right
import tkinter as tk


def _utf16_offsets(text: str) -> list[int]:
    offsets = [0]
    for char in text:
        offsets.append(offsets[-1] + (2 if ord(char) > 0xFFFF else 1))
    return offsets


def _scalar_delete_span(offsets, caret, selection, *, backward):
    if selection is not None and selection[0] < selection[1]:
        start, end = selection
    elif backward and caret > 0:
        start = end = caret
        start -= 1
    elif not backward and caret < offsets[-1]:
        start, end = caret, caret + 1
    else:
        return None
    return bisect_right(offsets, start) - 1, bisect_left(offsets, end)


def _delete_utf16_split(widget, *, backward: bool) -> bool:
    """Return False for native scalar-indexed widgets (e.g. Tk 9)."""
    vertical = isinstance(widget, tk.Text)
    if str(widget.cget("state")) != "normal":
        return False
    original = widget.get("1.0", "end-1c") if vertical else widget.get()
    if not any(ord(char) > 0xFFFF for char in original):
        return False
    offsets = _utf16_offsets(original)
    end = offsets[-1]
    # Tk 8.6 Text can change its reported line length when a mark itself
    # splits a non-BMP character. Inspect Tcl's representation of the
    # unsplit value instead of trusting that mutable Text index.
    if int(widget.tk.call("string", "length", original)) != end:
        return False
    if vertical:
        if "\n" in original:
            return False   # this adapter is only for single-headword Text
        # Windows Tk returns a UTF-16 surrogate when a Text mark lies
        # inside a supplementary character; some Unix builds instead
        # return truncated UTF-8 bytes as surrogate escapes. Both are
        # views of the same intact string, not replacement characters.
        utf16 = original.encode("utf-16-le", errors="surrogatepass")
        encoded = original.encode("utf-8", errors="surrogateescape")
        byte_offsets = [0]
        for char in original:
            byte_offsets.append(byte_offsets[-1] + len(char.encode("utf-8", errors="surrogateescape")))

        def text_position(index):
            prefix = widget.get("1.0", index)
            units = prefix.encode("utf-16-le", errors="surrogatepass")
            if utf16.startswith(units):
                return len(units) // 2
            try:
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

        caret = text_position("insert")
        selected = widget.tag_ranges("sel")
        selection = tuple(text_position(i) for i in selected) if len(selected) == 2 else None
    else:
        caret = widget.index("insert")
        selection = (widget.index("sel.first"), widget.index("sel.last")) if widget.selection_present() else None
    if caret is None or not 0 <= caret <= end:
        return True
    if selection is not None and (None in selection or not 0 <= selection[0] <= selection[1] <= end):
        return True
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


def bind_headword_keyboard(widget, may_edit) -> None:
    """Keep the batch guard and native shortcuts; fix plain Delete/Backspace."""
    def on_key(event):
        decision = may_edit(event)
        if decision is not None:
            return decision
        if event.keysym not in ("Delete", "BackSpace") or event.state & (0x1 | 0x4 | 0x8 | 0x20000):
            return None
        if _delete_utf16_split(widget, backward=event.keysym == "BackSpace"):
            return "break"
        return None
    widget.bind("<KeyPress>", on_key)
