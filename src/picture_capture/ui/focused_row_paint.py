"""Focused Review's disposable row widgets and private display pixels.

The workflow owner retains batch admission, row-list reset, and focus.
This synchronous painter retains the original per-row identity witnesses.
"""
from __future__ import annotations

from PIL import Image as _PillowImage, ImageTk as _PillowImageTk

from .appearance import themed_display_image as _native_themed_display_image
from .review_wheel_bindings import bind_review_wheel_widgets
from .review_digit_shortcut import bind_review_digit_shortcut

_NATIVE_PHOTO = _PillowImageTk.PhotoImage


def focused_row_photo(deps, crops, index, appearance_mode):
    """Close native private display pixels after the synchronous Tk upload.

    The original crop can belong to the batch cache or an external caller.
    Custom theme/PhotoImage adapters may retain their arguments, so keep
    their historical behavior rather than assuming native ownership.
    """
    Image = deps.Image
    photo_factory = deps.ImageTk.PhotoImage
    theme = deps.themed_display_image
    placeholder = index >= len(crops)
    crop = Image.new("RGB", (320, 36), "white") if placeholder else crops[index]
    native_photo = photo_factory is _NATIVE_PHOTO
    themed = None
    try:
        themed = theme(crop, appearance_mode)
        return photo_factory(themed)
    finally:
        if native_photo and theme is _native_themed_display_image:
            if themed is not crop and isinstance(themed, _PillowImage.Image):
                themed.close()
            if placeholder and Image is _PillowImage:
                crop.close()


def paint_focused_rows(self, deps, targets, crops, font_spec, reference_words):
    tk, ttk = deps.tk, deps.ttk
    for index, target in enumerate(targets):
        row = ttk.Frame(
            self.rows, padding=(6, 4), style="PCR.Surface.TFrame"
        )
        row.grid(row=index, column=0, sticky="ew", padx=4, pady=(2, 5))
        row.columnconfigure(0, weight=1)

        header = ttk.Frame(row, style="PCR.Surface.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        reason = "；".join(str(value) for value in target.get("reasons", ())) or "—"
        ttk.Label(
            header,
            text=(
                f"{target['page_name']} | 第{int(target.get('column_number', 1))}栏 | "
                f"序号 {int(target.get('sequence_number', index + 1))} | 原因：{reason}"
            ),
            style="PCR.Header.TLabel",
        ).pack(side="left")

        photo = focused_row_photo(deps, crops, index, self.parent.appearance_mode)
        self.filter_thumbnails.append(photo)
        ttk.Label(
            row, image=photo, style="PCR.Crop.TLabel",
        ).grid(row=1, column=0, sticky="ew", pady=(4, 2))

        value = str(target.get("current_word", target.get("original_word", "")))
        variable = tk.StringVar(value=value)
        self.filter_vars.append(variable)
        editor_bg, editor_fg, selection_bg, selection_fg = (
            self._review_membership_colors(value in reference_words)
        )
        editor_row = ttk.Frame(row, style="PCR.Surface.TFrame")
        editor_row.grid(row=2, column=0, sticky="ew")
        editor = tk.Entry(
            editor_row, textvariable=variable, font=font_spec,
            bg=editor_bg, foreground=editor_fg, insertbackground=editor_fg,
            selectbackground=selection_bg, selectforeground=selection_fg,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=editor_bg, highlightcolor=editor_bg,
        )
        editor._pc_skip_classic_appearance = True
        editor.pack(
            side="left", fill="x", expand=True,
            ipady=max(0, int(self.parent.settings.review_entry_vertical_padding)),
        )
        ttk.Button(
            editor_row, text="填充OCR结果",
            command=lambda i=index: self._fill_filter_ocr_result(i),
            style="PCR.Compact.TButton",
        ).pack(side="right", padx=(5, 0))
        self.filter_editors.append(editor)

        def commit_bound_filter_var(
            *_trace_args, i=index, expected_var=variable, expected_target=target,
        ) -> None:
            # A Tk StringVar write captures paste, cut, replacement and IME
            # commits even when the platform emits no KeyRelease. An old
            # variable may still outlive a batch redraw: never reuse its
            # row index for a newly rendered page/XY owner.
            if (
                not getattr(self, "_filter_rows_active", False)
                or i >= len(self.filter_vars)
                or self.filter_vars[i] is not expected_var
                or i >= len(self._filter_current_batch_targets)
                or self._filter_current_batch_targets[i] is not expected_target
            ):
                return
            self._commit_filter_editor_value(i)

        variable.trace_add("write", commit_bound_filter_var)
        editor.bind("<FocusIn>", lambda _event, i=index: self._set_filter_active(i))
        bind_review_digit_shortcut(self, editor, variable)
        editor.bind("<KeyRelease>", lambda event, i=index: self._on_filter_key(event, i))
        editor.bind("<FocusOut>", lambda _event, callback=commit_bound_filter_var: callback())
        editor.bind("<Return>", lambda _event, i=index: self._focus_filter_index(i + 1))
        editor.bind("<Up>", lambda _event, i=index: self._focus_filter_index(i - 1))
        editor.bind("<Down>", lambda _event, i=index: self._focus_filter_index(i + 1))
        bind_review_wheel_widgets(self, editor, stable_host=self.rows)
