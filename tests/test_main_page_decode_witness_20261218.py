"""The asynchronous Main and startup workers must decode the witnessed scan."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from picture_capture.ui import project_session_workflow as session
from picture_capture.persistence.project_storage import ocr_cache_root, ppp_read_path_for_image
from picture_capture.io.formats import pdic_path
from picture_capture.ui.page_load_freshness import page_load_source_stamp
from picture_capture.preprocess.analysis_image import normalize_page_rgb
from picture_capture.preprocess.page_pixels import (
    normalize_owned_decoder_rgb, decoder_has_normalized_gray_pixels,
)
from picture_capture.preprocess.image_metadata_status import image_dpi


def observe(page):
    return page_load_source_stamp(page, page.parent, pdic_path=pdic_path,
                                  ppp_read_path=ppp_read_path_for_image, ocr_root=ocr_cache_root)


def decode(page, expected, *, normalize=None):
    from picture_capture.ui.page_load_freshness import decode_observed_page
    return decode_observed_page(
        page, expected, open_image=Image.open, dpi=image_dpi,
        normalize=normalize or (lambda opened: normalize_owned_decoder_rgb(opened, normalize_page_rgb)),
        grayscale=lambda opened: decoder_has_normalized_gray_pixels(opened, normalize_page_rgb),
    )


def test_project_startup_worker_uses_bound_source_when_scan_link_is_retargeted(tmp_path, monkeypatch):
    from picture_capture import app as app_module

    root = tmp_path / "project"
    root.mkdir()
    a, b = tmp_path / "source-a.png", tmp_path / "source-b.png"
    page = root / "001.png"
    Image.new("RGB", (12, 16), "white").save(a)
    Image.new("RGB", (12, 16), "black").save(b)
    try:
        page.symlink_to(a)
    except (OSError, NotImplementedError):
        pytest.skip("filesystem does not allow symlinks")
    deps = app_module._project_session_deps()
    jobs, statuses = [], []
    app = SimpleNamespace(
        project=None, _batch_active=False, _ui_worker_key_active=lambda _: False,
        _preprocess_mode_active=lambda: False, review_window=None,
        _flush_deferred_page_save=lambda: None,
        canvas=SimpleNamespace(winfo_width=lambda: 900), appearance_mode="light",
        status_var=SimpleNamespace(set=statuses.append),
        _normalize_suffix=lambda suffix: suffix.lower(),
        _start_ui_worker=lambda *args, **kwargs: jobs.append(args) or 1,
    )
    original = Image.open
    switched = []
    def retarget(source, *args, **kwargs):
        # Only the scan decoder is manipulated; other Pillow readers are normal.
        if isinstance(source, (str, Path)) and Path(source) != page:
            return original(source, *args, **kwargs)
        if not isinstance(source, (str, Path)) and not (
            hasattr(source, "fileno") and os.fstat(source.fileno()).st_ino == a.stat().st_ino
        ):
            return original(source, *args, **kwargs)
        page.unlink()
        page.symlink_to(b)
        try:
            switched.append(True)
            return original(source, *args, **kwargs)
        finally:
            page.unlink()
            page.symlink_to(a)
    monkeypatch.setattr(Image, "open", retarget)
    session._load_project(app, deps, root, requested_suffix=".png")
    assert len(jobs) == 1 and jobs[0][0] == "project-load"
    project, index, payload, *_ = jobs[0][1]()
    try:
        assert switched and project.images[index] == page and app.project is None
        assert payload["page_load_source_stamp"] is not None
        assert payload["image"].getpixel((0, 0)) == (255, 255, 255)
    finally:
        payload.release_unadopted()


@pytest.mark.parametrize("kind,mode", [
    ("png", "RGB"), ("png", "L"), ("png", "RGBA"),
    ("jpg", "RGB"), ("bmp", "RGB"), ("tiff", "RGB"), ("tiff", "L"),
])
def test_bound_decoder_preserves_supported_scan_pixel_and_metadata_contract(tmp_path, kind, mode):
    page = tmp_path / f"scan.{kind}"
    with Image.new(mode, (17, 23)) as image:
        image.save(page, dpi=(300, 300))
    with Image.open(page) as opened:
        expected_dpi = image_dpi(opened.info)
        expected_image = normalize_owned_decoder_rgb(opened, normalize_page_rgb)
        expected_gray = decoder_has_normalized_gray_pixels(opened, normalize_page_rgb)
    witness = observe(page)
    assert witness is not None
    actual, dpi, gray = decode(page, witness)
    try:
        assert (actual.size, actual.mode, actual.tobytes(), dpi, gray) == (
            expected_image.size, expected_image.mode, expected_image.tobytes(), expected_dpi, expected_gray
        )
        assert observe(page) == witness
    finally:
        actual.close()
        expected_image.close()


def test_in_place_decode_write_restore_refuses_and_releases_pixels(tmp_path):
    page = tmp_path / "scan.png"
    Image.new("RGB", (17, 23), "white").save(page)
    witness = observe(page)
    original_bytes = page.read_bytes()
    info = page.stat()
    allocated = []
    write_succeeded = []
    def normalize(opened):
        image = normalize_owned_decoder_rgb(opened, normalize_page_rgb)
        allocated.append(image)
        try:
            with page.open("r+b") as writer:
                writer.write(b"x")
                writer.seek(0)
                writer.write(original_bytes)
                writer.flush()
                os.fsync(writer.fileno())
            write_succeeded.append(True)
            os.utime(page, ns=(info.st_atime_ns, info.st_mtime_ns))
        except PermissionError:
            # Some platforms deny writes while the read handle is open.
            pass
        return image
    try:
        result = decode(page, witness, normalize=normalize)
    except OSError as error:
        assert "源图" in str(error)
        assert write_succeeded
        with pytest.raises(ValueError):
            allocated[0].getpixel((0, 0))
    else:
        assert not write_succeeded
        assert result[0].getpixel((0, 0)) == (255, 255, 255)
        result[0].close()
    assert page.read_bytes() == original_bytes


def test_decoder_rejects_different_file_with_identical_path_witness_label(tmp_path):
    """Cross-platform identity check; no symlink privileges required."""
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGB", (17, 23), "white").save(a)
    Image.new("RGB", (17, 23), "black").save(b)
    original = observe(a)
    assert original is not None
    mislabeled = ((str(b), *original[0][1:]), *original[1:])
    with pytest.raises(OSError, match="源图"):
        decode(b, mislabeled)


@pytest.mark.parametrize("format_name", ["rotated_jpeg", "multipage_tiff", "palette_png"])
def test_bound_decoder_preserves_nontrivial_scan_normalization(tmp_path, format_name):
    page = tmp_path / {
        "rotated_jpeg": "scan.jpg", "multipage_tiff": "scan.tiff", "palette_png": "scan.png"
    }[format_name]
    with Image.new("RGB", (17, 23), "white") as first:
        first.putpixel((2, 8), (170, 40, 90))
        if format_name == "rotated_jpeg":
            exif = first.getexif()
            exif[274] = 6
            first.save(page, exif=exif)
        elif format_name == "multipage_tiff":
            with Image.new("RGB", (17, 23), "black") as second:
                first.save(page, save_all=True, append_images=[second])
        else:
            with first.convert("P") as indexed:
                indexed.save(page, transparency=0)
    with Image.open(page) as opened:
        expected_dpi = image_dpi(opened.info)
        prior = normalize_owned_decoder_rgb(opened, normalize_page_rgb)
        known_gray = decoder_has_normalized_gray_pixels(opened, normalize_page_rgb)
    witness = observe(page)
    actual, dpi, gray = decode(page, witness)
    try:
        assert (actual.size, actual.mode, actual.tobytes(), dpi, gray) == (
            prior.size, prior.mode, prior.tobytes(), expected_dpi, known_gray
        )
        assert observe(page) == witness
    finally:
        actual.close()
        prior.close()


@pytest.mark.parametrize("kind", ["pdic", "ppp"])
def test_project_startup_rejects_primary_retarget_before_commit(tmp_path, monkeypatch, kind):
    from picture_capture import app as app_module

    root = tmp_path / "project"
    root.mkdir()
    page = root / "001.png"
    with Image.new("RGB", (12, 16), "white") as image:
        image.save(page)
    deps = app_module._project_session_deps()
    # Bootstrap managed storage before placing sidecars, so both observations
    # select the same real route as production.
    deps.ProjectState.open(root)
    pdic = deps.pdic_path(page) if kind == "pdic" else deps.ppp_read_path_for_image(page)
    pdic.parent.mkdir(parents=True, exist_ok=True)
    a, b = tmp_path / "one.data", tmp_path / "two.data"
    if kind == "pdic":
        a.write_text("原#3#4#25#25#001#@#@\n", encoding="utf-8")
        b.write_text("另#5#6#42#38#001#@#@\n", encoding="utf-8")
    else:
        a.write_text("1\tA\t|1,2|3,4|5,6\n", encoding="utf-8")
        b.write_text("1\tB\t|4,5|6,7|8,9\n", encoding="utf-8")
    linked = True
    try:
        pdic.symlink_to(a)
    except (OSError, NotImplementedError):
        # Windows may forbid symlink creation; still supply a real, distinct
        # file handle at the same data-read seam without changing the path.
        linked = False
        pdic.write_bytes(a.read_bytes())
    jobs, statuses, errors = [], [], []
    app = SimpleNamespace(
        project=None, _batch_active=False, _ui_worker_key_active=lambda _: False,
        _preprocess_mode_active=lambda: False, review_window=None,
        _flush_deferred_page_save=lambda: None,
        canvas=SimpleNamespace(winfo_width=lambda: 900), appearance_mode="light",
        status_var=SimpleNamespace(set=statuses.append),
        _normalize_suffix=lambda suffix: suffix.lower(),
        _start_ui_worker=lambda *args, **kwargs: jobs.append(args) or 1,
        show_error=lambda *args: errors.append(args),
    )
    original = Path.open
    swaps = []
    def retarget(path, *args, **kwargs):
        import sys
        if path != pdic or sys._getframe(1).f_code.co_name in {
            "page_load_source_stamp", "_prefetch_section_content_digest",
        }:
            return original(path, *args, **kwargs)
        if not linked:
            swaps.append(True)
            return original(b, *args, **kwargs)
        pdic.unlink()
        pdic.symlink_to(b)
        try:
            stream = original(path, *args, **kwargs)
            swaps.append(True)
            return stream
        finally:
            pdic.unlink()
            pdic.symlink_to(a)
    monkeypatch.setattr(Path, "open", retarget)
    session._load_project(app, deps, root, requested_suffix=".png")
    assert len(jobs) == 1
    try:
        result = jobs[0][1]()
    except OSError as error:
        jobs[0][3](error, "")
        assert errors and ("词条文件" if kind == "pdic" else "PPP") in str(errors[0][1])
    else:
        result[2].release_unadopted()
        pytest.fail("startup accepted primary sidecar from a different file handle")
    assert swaps and app.project is None and (not linked or pdic.resolve() == a)
