"""One atomic printable-digit insertion for both Review editor layouts."""
from bisect import bisect_left, bisect_right
import tkinter as tk

from .widgets.headword_delete import _utf16_offsets


def bind_review_digit_shortcut(review, editor, variable, *, append=False):
    """Run after the existing edit guard, before Tk's native digit insertion."""
    def mapped_key(event):
        char = getattr(event, "char", "")
        if (len(char) != 1 or char not in review.DIGIT_KEYS
                or event.state & (0x4 | 0x8 | 0x20000)
                or not review.replace_digits.get()
                or str(editor.cget("state")) != "normal"):
            return None
        replacement = review.digit_map_vars[review.DIGIT_KEYS.index(char)].get()
        if not replacement:
            return None
        return _insert_mapped_word(editor, variable, replacement)

    # The ordinary Review widget already has a guarded KeyPress binding.
    # Adding (not replacing) this callback preserves its early "break".
    if append:
        editor.bind("<KeyPress>", mapped_key, add="+")
    else:
        editor.bind("<KeyPress>", mapped_key)


def _insert_mapped_word(editor, variable, replacement):
    text = variable.get()
    # Tk 8.6 Entry indices use UTF-16 units; Tk 9 uses Unicode scalars.
    # Expand a split selection to whole scalars instead of slicing the
    # Python string at native offsets. A split caret snaps forward.
    offsets = list(range(len(text) + 1))
    native_length = int(editor.tk.call("string", "length", text))
    if native_length != len(text):
        offsets = _utf16_offsets(text)
    if int(editor.index("end")) != offsets[-1] or native_length != offsets[-1]:
        return "break"  # no trustworthy word/index correspondence
    caret = int(editor.index("insert"))
    start = stop = bisect_left(offsets, caret)
    preserved = None
    if editor.selection_present():
        first, last = editor.index("sel.first"), editor.index("sel.last")
        first_scalar = bisect_right(offsets, first) - 1
        last_scalar = bisect_left(offsets, last)
        if first <= caret <= last:
            start, stop = first_scalar, last_scalar
        else:
            # Native EntryInsert only replaces a selection at the caret.
            movement = len(replacement) if caret < first else 0
            preserved = (first_scalar + movement, last_scalar + movement)

    result = text[:start] + replacement + text[stop:]
    # One StringVar write: neither Main's preview trace nor focused Review's
    # pending-save trace observes an empty or intermediate digit-only word.
    variable.set(result)
    try:
        editor.selection_clear()
        def length(value):
            return int(editor.tk.call("string", "length", value))
        editor.icursor(length(text[:start] + replacement))
        if preserved is not None:
            editor.selection_range(*(length(result[:index]) for index in preserved))
        editor.tk.call("tk::EntrySeeInsert", editor._w)
    except tk.TclError:
        # A synchronous trace may have replaced the editor. The value was
        # already delivered to its owning variable; never replay the edit.
        pass
    return "break"
