"""The dark crop shortcut trusts only exact native gray worker deliveries."""
from contextlib import closing
from types import SimpleNamespace as NS

import pytest
from PIL import Image, ImageTk

from picture_capture.ui import review_crop_actions
from picture_capture.ui.appearance import themed_display_image
from picture_capture.ui.review_trace_lifecycle import (
    native_gray_review_crops, note_review_crop_delivery,
    owned_review_crop_delivery, review_delivery_proves_gray,
)


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L"])
def test_proven_crop_shape_rejects_noncanonical_output(mode):
    owner = NS()
    with closing(Image.new(mode, (20, 10), "white")) as crop:
        crops = native_gray_review_crops([crop])
        with owned_review_crop_delivery(owner, crops) as delivery:
            delivery.offered = True
            note_review_crop_delivery(owner, crops, adopted=True)
            assert review_delivery_proves_gray(owner, 0, crop) is (mode == "RGB")
        assert not review_delivery_proves_gray(owner, 0, crop)


def test_transparency_or_mismatched_owner_never_transfers_gray_proof():
    owner, other = NS(), NS()
    with closing(Image.new("RGB", (20, 10), "white")) as crop, closing(Image.new("RGB", (20, 10), "red")) as replacement:
        crop.info["transparency"] = (255, 255, 255)
        crops = native_gray_review_crops([crop])
        with owned_review_crop_delivery(owner, crops) as delivery:
            delivery.offered = True
            note_review_crop_delivery(owner, crops, adopted=True)
            assert not review_delivery_proves_gray(owner, 0, crop)
        crop.info.clear()
        crops = native_gray_review_crops([crop])
        with owned_review_crop_delivery(owner, crops) as delivery:
            delivery.offered = True
            note_review_crop_delivery(owner, crops)
            assert not review_delivery_proves_gray(owner, 0, crop)
            note_review_crop_delivery(owner, crops, adopted=True)
            assert review_delivery_proves_gray(owner, 0, crop)
            assert not review_delivery_proves_gray(other, 0, crop)
            assert not review_delivery_proves_gray(owner, 0, replacement)
            assert not review_delivery_proves_gray(owner, 1, crop)
        assert not review_delivery_proves_gray(owner, 0, crop)


@pytest.mark.parametrize("scenario", ["owned-gray", "borrowed-gray", "colored", "replaced", "light", "custom-theme"])
def test_real_tk_crop_theme_exact_and_no_stale_proof(create_native_tk, monkeypatch, scenario):
    root = create_native_tk()
    try:
        source = Image.new("RGB", (611, 6), "white")
        source.putpixel((10, 2), (20, 20, 20))
        replacement = source.copy()
        replacement.putpixel((610, 5), (20, 21, 20))
        with closing(source), closing(replacement):
            if scenario == "colored":
                crops = [replacement]
            else:
                crops = native_gray_review_crops([source])
            if scenario == "borrowed-gray":
                crops = list(crops)
            view = NS(parent=NS(appearance_mode="light" if scenario == "light" else "dark"),
                      _review_display_crops=list(crops))
            if scenario == "replaced":
                view._review_display_crops[0] = replacement
            actual_source = view._review_display_crops[0]
            before = actual_source.tobytes()
            theme = themed_display_image
            if scenario == "custom-theme":
                theme = lambda crop, mode: themed_display_image(crop, mode)
            deps = NS(ImageTk=ImageTk, themed_display_image=theme)
            expected = theme(actual_source, view.parent.appearance_mode)
            try:
                expected_photo = ImageTk.PhotoImage(expected, master=root)
            finally:
                if expected is not actual_source:
                    expected.close()
            calls = []
            native = review_crop_actions._dark_grayscale_display_image
            monkeypatch.setattr(review_crop_actions, "_dark_grayscale_display_image",
                                lambda gray: calls.append(gray) or native(gray))
            with owned_review_crop_delivery(view, crops) as delivery:
                delivery.offered = True
                note_review_crop_delivery(view, crops, adopted=True)
                actual = review_crop_actions._ordinary_review_photo(view, deps, 0)
                with closing(ImageTk.getimage(actual)) as rendered, closing(ImageTk.getimage(expected_photo)) as witness:
                    assert rendered.size == witness.size and rendered.tobytes() == witness.tobytes()
            assert len(calls) == int(scenario == "owned-gray")
            assert actual_source.tobytes() == before
            # The same object later has no live delivery witness.
            later = review_crop_actions._ordinary_review_photo(view, deps, 0)
            with closing(ImageTk.getimage(later)) as rendered, closing(ImageTk.getimage(expected_photo)) as witness:
                assert rendered.tobytes() == witness.tobytes()
            assert len(calls) == int(scenario == "owned-gray")
            for gray in calls:
                with pytest.raises(ValueError, match="closed"):
                    gray.getpixel((0, 0))
            del actual, later, expected_photo
    finally:
        root.destroy()


def test_native_worker_delivery_gray_then_color_save_reopen(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA",
                                         "LOCALAPPDATA", "XDG_CONFIG_HOME",
                                         "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    run = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
                         env=env, capture_output=True, text=True, timeout=90)
    if run.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(run.stderr.strip())
    assert run.returncode == 0, run.stdout + run.stderr


def _exercise_project(tmp_path):
    import sys
    import tkinter as tk
    from time import monotonic, sleep
    from PIL import ImageDraw
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path

    project = tmp_path / "dictionary"
    project.mkdir()
    ensure_project_storage(project, __version__)
    pages = [project / "001.png", project / "002.png"]
    original_rows = [("啁𠯩", 80, 76), ("第二", 85, 182)]
    for index, page in enumerate(pages):
        with Image.new("L" if index == 0 else "RGB", (640, 460), "white") as scan:
            draw = ImageDraw.Draw(scan)
            for y in (75, 180):
                draw.rectangle((70, y, 210, y+12), fill=25 if index == 0 else (25, 25, 25))
            if index:
                scan.putpixel((81, 77), (240, 20, 20))
            scan.save(page)
        assert write_pdic(pdic_path(page), [Entry(*row) for row in original_rows],
                          640, (page.stem, "@", "@"))
    original_scans = [page.read_bytes() for page in pages]
    AppSettings(columns=1, column_width=500, review_network_lookup_enabled=False).to_json(settings_path(project))
    try:
        app = build_application().PictureCaptureApp()
    except tk.TclError as error:
        if sys.platform.startswith("linux") and "display" in str(error).lower():
            print(error, file=sys.stderr)
            return 77
        raise
    errors = []
    app.report_callback_exception = lambda *args: errors.append(args)
    calls = []
    native = review_crop_actions._dark_grayscale_display_image
    review_crop_actions._dark_grayscale_display_image = lambda gray: calls.append(gray.size) or native(gray)

    def wait(predicate):
        deadline = monotonic() + 22
        while monotonic() < deadline:
            app.update()
            assert not errors, errors
            if predicate():
                return
            sleep(.02)
        raise AssertionError(f"wait timeout: {app.status_var.get()}")

    def rows(page):
        return [(r.word, r.x, r.y) for r in read_pdic(pdic_path(page))]

    def open_review(page):
        app.open_review()
        review = app.review_window
        wait(lambda: len(review.editors) == 2 and review._rendered_page_stem == page.stem)
        assert len(review.thumbnails) == 2
        for crop, photo in zip(review._review_display_crops, review.thumbnails, strict=True):
            with closing(themed_display_image(crop, "dark")) as expected:
                with closing(ImageTk.getimage(photo)) as actual:
                    expected_photo = ImageTk.PhotoImage(expected, master=app)
                    with closing(ImageTk.getimage(expected_photo)) as expected_tk:
                        assert actual.tobytes() == expected_tk.tobytes()
        return review

    try:
        app._load_project(project)
        wait(lambda: app.current_page == pages[0] and app.image is not None)
        app.autosave_var.set(False)
        app.toggle_autosave()
        app.set_appearance_mode("dark", persist=False)
        review = open_review(pages[0])
        assert len(calls) >= 2
        review.editors[0].insert("end", "尾")
        assert review.save()
        edited = [("啁𠯩尾", 80, 76), original_rows[1]]
        assert rows(pages[0]) == edited
        review._close_review()
        wait(lambda: app.review_window is None)
        assert app.load_page(1) is not False
        before = len(calls)
        review = open_review(pages[1])
        assert len(calls) == before, "color source must not inherit prior gray proof"
        assert rows(pages[1]) == original_rows
        review._close_review()
        wait(lambda: app.review_window is None)
        assert app.load_page(0) is not False
        review = open_review(pages[0])
        assert [var.get() for var in review.vars] == [r[0] for r in edited]
        assert len(calls) > before
        assert rows(pages[0]) == edited
        assert [page.read_bytes() for page in pages] == original_scans
    finally:
        app.destroy()
    return 0


if __name__ == "__main__":
    import sys
    from pathlib import Path
    raise SystemExit(_exercise_project(Path(sys.argv[1])))
