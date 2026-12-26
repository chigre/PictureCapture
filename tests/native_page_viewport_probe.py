"""Minimal real-Tk viewport probe; no GUI shell or pytest import."""
from __future__ import annotations

import faulthandler
import sys
from time import monotonic, sleep


def wait_for_native_page_tree(root, tree, iid=None):
    """Pump one pending event at a time, with a real mapping deadline."""
    import _tkinter

    root.deiconify()
    deadline = monotonic() + 5.0
    while True:
        root.tk.dooneevent(_tkinter.ALL_EVENTS | _tkinter.DONT_WAIT)
        if tree.winfo_ismapped() and tree.winfo_height() > 1 and (iid is None or tree.bbox(iid)):
            return
        if monotonic() >= deadline:
            raise AssertionError("native page tree did not map and lay out within 5 seconds")
        sleep(0.005)


def _phase(name):
    print(f"native viewport: {name}", file=sys.stderr, flush=True)


def exercise_native_page_viewport(create_native_tk, rows, height, scroll):
    _phase("import viewport owners")
    from tkinter import ttk
    from picture_capture.ui.page_list_grid import page_grid_segments
    from picture_capture.ui.page_thumbnails import visible_page_iids

    assert "picture_capture.app" not in sys.modules, "viewport probe imported the GUI shell"
    _phase("create Tk root")
    root = create_native_tk()
    try:
        _phase("build rows")
        root.geometry(f"700x{height}")
        tree = ttk.Treeview(root, columns=("page", "lined"), show="headings")
        tree.pack(fill="both", expand=True)
        for i in range(rows):
            tree.insert("", "end", iid=str(i), values=(i, i))
        _phase("map and lay out")
        wait_for_native_page_tree(root, tree, "0" if rows else None)
        _phase("scroll and settle")
        tree.yview_moveto(scroll)
        root.update_idletasks()
        h, w = tree.winfo_height(), tree.winfo_width()
        _phase("dense pixel oracle")
        hits = [str(tree.identify_row(y) or "") for y in range(h)]
        expected_iids = list(dict.fromkeys(iid for iid in hits[::8] + hits[-1:] if iid))
        assert visible_page_iids(tree) == expected_iids
        expected = [(0, y - 1, w, 1) for y in range(1, h)
                    if hits[y - 1] and hits[y] != hits[y - 1]]
        if any(hits):
            top = next(y for y, iid in enumerate(hits) if iid)
            for column in ("page", "lined"):
                cell = tree.bbox(hits[top], column)
                if cell:
                    boundary = cell[0] + cell[2] - 1
                    if 0 < boundary < w:
                        expected.append((boundary, top, 1, h - top))
        assert page_grid_segments(tree) == expected
    finally:
        _phase("destroy Tk root")
        root.destroy()
    _phase("complete")


def main():
    import tkinter as tk

    assert len(sys.argv) == 4

    def create():
        try:
            return tk.Tk()
        except tk.TclError as exc:
            message = str(exc).lower()
            if sys.platform.startswith("linux") and (
                "no display name and no $display environment variable" in message
                or "couldn't connect to display" in message
            ):
                print(exc, file=sys.stderr, flush=True)
                raise SystemExit(77) from exc
            raise

    exercise_native_page_viewport(create, int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]))


if __name__ == "__main__":
    faulthandler.enable()
    faulthandler.dump_traceback_later(20)
    try:
        main()
    finally:
        faulthandler.cancel_dump_traceback_later()
